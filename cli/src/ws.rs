use base64::Engine;
use std::io::{self, Read, Write};
use std::net::{SocketAddr, TcpStream, ToSocketAddrs};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const WS_MAGIC_GUID: &str = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";

#[derive(Debug)]
pub enum WsPoll {
    Text(String),
    Closed(Option<u16>, String),
    Timeout,
}

pub struct WsClient {
    stream: TcpStream,
    buf: Vec<u8>,
    rng_state: u64,
}

impl WsClient {
    pub fn connect(host: &str, port: u16, token: &str, timeout: Duration) -> io::Result<Self> {
        let addr = resolve_addr(host, port)?;
        let stream = TcpStream::connect_timeout(&addr, timeout)?;
        stream.set_read_timeout(Some(timeout))?;
        stream.set_write_timeout(Some(timeout))?;
        let _ = stream.set_nodelay(true);

        let mut client = Self {
            stream,
            buf: Vec::with_capacity(8192),
            rng_state: seed_rng(),
        };
        client.handshake(host, port, token)?;
        Ok(client)
    }

    pub fn set_read_timeout(&self, timeout: Option<Duration>) -> io::Result<()> {
        self.stream.set_read_timeout(timeout)
    }

    fn next_rand(&mut self) -> u64 {
        // xorshift64* for WebSocket key and frame masking
        let mut x = self.rng_state;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        self.rng_state = x;
        x.wrapping_mul(0x2545_F491_4F6C_DD1D)
    }

    fn random_bytes<const N: usize>(&mut self) -> [u8; N] {
        let mut out = [0u8; N];
        let mut i = 0;
        while i < N {
            let v = self.next_rand().to_le_bytes();
            let take = (N - i).min(8);
            out[i..i + take].copy_from_slice(&v[..take]);
            i += take;
        }
        out
    }

    fn handshake(&mut self, host: &str, port: u16, token: &str) -> io::Result<()> {
        let raw_key: [u8; 16] = self.random_bytes();
        let ws_key = base64::engine::general_purpose::STANDARD.encode(raw_key);

        let req = format!(
            "GET / HTTP/1.1\r\n\
             Host: {host}:{port}\r\n\
             Upgrade: websocket\r\n\
             Connection: Upgrade\r\n\
             Sec-WebSocket-Key: {ws_key}\r\n\
             Sec-WebSocket-Version: 13\r\n\
             X-Pebble-Token: {token}\r\n\r\n"
        );
        self.stream.write_all(req.as_bytes())?;
        self.stream.flush()?;

        let header_end = self.read_until_header_end()?;
        let header_bytes = self.buf[..header_end].to_vec();
        self.buf.drain(..header_end);

        let header_text = String::from_utf8_lossy(&header_bytes);
        let mut lines = header_text.split("\r\n");
        let status_line = lines.next().unwrap_or("");
        if !status_line.contains(" 101 ") {
            return Err(io::Error::new(
                io::ErrorKind::ConnectionRefused,
                format!("WebSocket upgrade failed: {status_line}"),
            ));
        }

        let mut accept_hdr: Option<String> = None;
        for line in lines {
            if let Some((name, val)) = line.split_once(':') {
                if name.trim().eq_ignore_ascii_case("sec-websocket-accept") {
                    accept_hdr = Some(val.trim().to_string());
                }
            }
        }

        let expected = expected_accept(&ws_key);
        match accept_hdr {
            Some(actual) if actual == expected => Ok(()),
            Some(actual) => Err(io::Error::new(
                io::ErrorKind::InvalidData,
                format!("Invalid Sec-WebSocket-Accept: {actual}"),
            )),
            None => Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "Missing Sec-WebSocket-Accept header",
            )),
        }
    }

    fn read_until_header_end(&mut self) -> io::Result<usize> {
        let mut tmp = [0u8; 2048];
        loop {
            if let Some(pos) = find_subsequence(&self.buf, b"\r\n\r\n") {
                return Ok(pos + 4);
            }
            if self.buf.len() > 64 * 1024 {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "HTTP response headers too large",
                ));
            }
            let n = self.stream.read(&mut tmp)?;
            if n == 0 {
                return Err(io::Error::new(
                    io::ErrorKind::UnexpectedEof,
                    "Connection closed during WebSocket handshake",
                ));
            }
            self.buf.extend_from_slice(&tmp[..n]);
        }
    }

    pub fn send_text(&mut self, text: &str) -> io::Result<()> {
        self.send_frame(0x1, text.as_bytes())
    }

    pub fn send_close(&mut self) -> io::Result<()> {
        let code: [u8; 2] = 1000u16.to_be_bytes();
        self.send_frame(0x8, &code)
    }

    fn send_pong(&mut self, payload: &[u8]) -> io::Result<()> {
        self.send_frame(0xA, payload)
    }

    fn send_frame(&mut self, opcode: u8, payload: &[u8]) -> io::Result<()> {
        let len = payload.len();
        let mut header = Vec::with_capacity(14);
        header.push(0x80 | (opcode & 0x0F));

        if len <= 125 {
            header.push(0x80 | (len as u8));
        } else if len <= u16::MAX as usize {
            header.push(0x80 | 126);
            header.extend_from_slice(&(len as u16).to_be_bytes());
        } else {
            header.push(0x80 | 127);
            header.extend_from_slice(&(len as u64).to_be_bytes());
        }

        let mask: [u8; 4] = self.random_bytes();
        header.extend_from_slice(&mask);

        let mut masked = Vec::with_capacity(len);
        for (idx, b) in payload.iter().enumerate() {
            masked.push(b ^ mask[idx & 3]);
        }

        self.stream.write_all(&header)?;
        if !masked.is_empty() {
            self.stream.write_all(&masked)?;
        }
        self.stream.flush()
    }

    pub fn poll_message(&mut self) -> io::Result<WsPoll> {
        let mut msg_opcode: Option<u8> = None;
        let mut assembled: Vec<u8> = Vec::new();

        loop {
            let (fin, opcode, payload) = match self.read_frame() {
                Ok(frame) => frame,
                Err(e)
                    if e.kind() == io::ErrorKind::WouldBlock
                        || e.kind() == io::ErrorKind::TimedOut =>
                {
                    if msg_opcode.is_none() {
                        return Ok(WsPoll::Timeout);
                    }
                    // Continue assembling a fragmented message across transient timeouts.
                    continue;
                }
                Err(e) => return Err(e),
            };

            match opcode {
                0x8 => {
                    let (code, reason) = parse_close_payload(&payload);
                    let _ = self.send_frame(0x8, &[]);
                    return Ok(WsPoll::Closed(code, reason));
                }
                0x9 => {
                    // Ping -> reply Pong immediately
                    let _ = self.send_pong(&payload);
                }
                0xA => {
                    // Pong -> ignore
                }
                0x1 | 0x2 => {
                    if fin && msg_opcode.is_none() {
                        let text = String::from_utf8(payload).map_err(|err| {
                            io::Error::new(io::ErrorKind::InvalidData, err.to_string())
                        })?;
                        return Ok(WsPoll::Text(text));
                    }
                    msg_opcode = Some(opcode);
                    assembled = payload;
                }
                0x0 => {
                    if msg_opcode.is_none() {
                        return Err(io::Error::new(
                            io::ErrorKind::InvalidData,
                            "Unexpected WebSocket continuation frame",
                        ));
                    }
                    assembled.extend_from_slice(&payload);
                    if fin {
                        let text = String::from_utf8(assembled).map_err(|err| {
                            io::Error::new(io::ErrorKind::InvalidData, err.to_string())
                        })?;
                        return Ok(WsPoll::Text(text));
                    }
                }
                other => {
                    return Err(io::Error::new(
                        io::ErrorKind::InvalidData,
                        format!("Unsupported WebSocket opcode: {other}"),
                    ));
                }
            }
        }
    }

    fn read_frame(&mut self) -> io::Result<(bool, u8, Vec<u8>)> {
        self.ensure_bytes(2)?;
        let b0 = self.buf[0];
        let b1 = self.buf[1];
        let fin = (b0 & 0x80) != 0;
        let opcode = b0 & 0x0F;
        let masked = (b1 & 0x80) != 0;
        let mut len_code = (b1 & 0x7F) as u64;
        let mut header_len = 2usize;

        if len_code == 126 {
            self.ensure_bytes(4)?;
            len_code = u16::from_be_bytes([self.buf[2], self.buf[3]]) as u64;
            header_len = 4;
        } else if len_code == 127 {
            self.ensure_bytes(10)?;
            len_code = u64::from_be_bytes([
                self.buf[2],
                self.buf[3],
                self.buf[4],
                self.buf[5],
                self.buf[6],
                self.buf[7],
                self.buf[8],
                self.buf[9],
            ]);
            header_len = 10;
        }

        if len_code > 128 * 1024 * 1024 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                format!("WebSocket frame too large: {len_code}"),
            ));
        }

        let mask_len = if masked { 4 } else { 0 };
        let total = header_len + mask_len + (len_code as usize);
        self.ensure_bytes(total)?;

        let mut payload = self.buf[header_len + mask_len..total].to_vec();
        if masked {
            let mask = &self.buf[header_len..header_len + 4];
            for (i, byte) in payload.iter_mut().enumerate() {
                *byte ^= mask[i & 3];
            }
        }
        self.buf.drain(..total);
        Ok((fin, opcode, payload))
    }

    fn ensure_bytes(&mut self, needed: usize) -> io::Result<()> {
        let mut tmp = [0u8; 8192];
        while self.buf.len() < needed {
            let n = self.stream.read(&mut tmp)?;
            if n == 0 {
                return Err(io::Error::new(
                    io::ErrorKind::UnexpectedEof,
                    "WebSocket connection closed",
                ));
            }
            self.buf.extend_from_slice(&tmp[..n]);
        }
        Ok(())
    }
}

fn parse_close_payload(payload: &[u8]) -> (Option<u16>, String) {
    if payload.len() >= 2 {
        let code = u16::from_be_bytes([payload[0], payload[1]]);
        let reason = String::from_utf8_lossy(&payload[2..]).to_string();
        (Some(code), reason)
    } else {
        (None, String::new())
    }
}

fn resolve_addr(host: &str, port: u16) -> io::Result<SocketAddr> {
    (host, port)
        .to_socket_addrs()?
        .next()
        .ok_or_else(|| io::Error::new(io::ErrorKind::AddrNotAvailable, "Could not resolve host"))
}

fn find_subsequence(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    haystack.windows(needle.len()).position(|w| w == needle)
}

fn seed_rng() -> u64 {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos() as u64)
        .unwrap_or(0x9E37_79B9_7F4A_7C15);
    let pid = std::process::id() as u64;
    let seed = nanos ^ pid.rotate_left(17) ^ 0xA076_1D64_78BD_642F;
    if seed == 0 {
        0xD1B5_4A32_D192_ED03
    } else {
        seed
    }
}

fn expected_accept(ws_key: &str) -> String {
    let input = format!("{ws_key}{WS_MAGIC_GUID}");
    let digest = sha1(input.as_bytes());
    base64::engine::general_purpose::STANDARD.encode(digest)
}

/// Minimal FIPS 180-4 SHA-1 used only for WebSocket Sec-WebSocket-Accept verification.
fn sha1(data: &[u8]) -> [u8; 20] {
    let mut h0: u32 = 0x67452301;
    let mut h1: u32 = 0xEFCDAB89;
    let mut h2: u32 = 0x98BADCFE;
    let mut h3: u32 = 0x10325476;
    let mut h4: u32 = 0xC3D2E1F0;

    let bit_len = (data.len() as u64).wrapping_mul(8);
    let mut padded = Vec::with_capacity(data.len() + 72);
    padded.extend_from_slice(data);
    padded.push(0x80);
    while (padded.len() % 64) != 56 {
        padded.push(0);
    }
    padded.extend_from_slice(&bit_len.to_be_bytes());

    for chunk in padded.chunks_exact(64) {
        let mut w = [0u32; 80];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([
                chunk[i * 4],
                chunk[i * 4 + 1],
                chunk[i * 4 + 2],
                chunk[i * 4 + 3],
            ]);
        }
        for i in 16..80 {
            w[i] = (w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16]).rotate_left(1);
        }

        let (mut a, mut b, mut c, mut d, mut e) = (h0, h1, h2, h3, h4);
        for (i, &wi) in w.iter().enumerate() {
            let (f, k) = match i {
                0..=19 => ((b & c) | ((!b) & d), 0x5A827999u32),
                20..=39 => (b ^ c ^ d, 0x6ED9EBA1u32),
                40..=59 => ((b & c) | (b & d) | (c & d), 0x8F1BBCDCu32),
                _ => (b ^ c ^ d, 0xCA62C1D6u32),
            };
            let temp = a
                .rotate_left(5)
                .wrapping_add(f)
                .wrapping_add(e)
                .wrapping_add(k)
                .wrapping_add(wi);
            e = d;
            d = c;
            c = b.rotate_left(30);
            b = a;
            a = temp;
        }

        h0 = h0.wrapping_add(a);
        h1 = h1.wrapping_add(b);
        h2 = h2.wrapping_add(c);
        h3 = h3.wrapping_add(d);
        h4 = h4.wrapping_add(e);
    }

    let mut out = [0u8; 20];
    out[0..4].copy_from_slice(&h0.to_be_bytes());
    out[4..8].copy_from_slice(&h1.to_be_bytes());
    out[8..12].copy_from_slice(&h2.to_be_bytes());
    out[12..16].copy_from_slice(&h3.to_be_bytes());
    out[16..20].copy_from_slice(&h4.to_be_bytes());
    out
}

#[cfg(test)]
mod tests {
    use super::expected_accept;

    #[test]
    fn rfc6455_accept_vector() {
        // RFC 6455 Section 1.3 test vector
        assert_eq!(
            expected_accept("dGhlIHNhbXBsZSBub25jZQ=="),
            "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="
        );
    }
}
