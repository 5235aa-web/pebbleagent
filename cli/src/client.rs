use crate::ws::{WsClient, WsPoll};
use serde_json::{json, Value};
use std::collections::VecDeque;
use std::io;
use std::time::{Duration, Instant};

#[derive(Debug, Clone)]
pub struct GatewayEvent {
    pub event_type: String,
    pub payload: Value,
}

pub struct RpcClient {
    ws: WsClient,
    next_id: u64,
    pending_events: VecDeque<GatewayEvent>,
}

impl RpcClient {
    pub fn connect(host: &str, port: u16, token: &str, timeout: Duration) -> io::Result<Self> {
        let ws = WsClient::connect(host, port, token, timeout)?;
        Ok(Self {
            ws,
            next_id: 1,
            pending_events: VecDeque::new(),
        })
    }

    pub fn send_request(&mut self, method: &str, params: Value) -> io::Result<String> {
        let rid = format!("cli_{}", self.next_id);
        self.next_id += 1;
        let payload = json!({
            "jsonrpc": "2.0",
            "id": rid,
            "method": method,
            "params": params,
        });
        let text = serde_json::to_string(&payload)
            .map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e.to_string()))?;
        self.ws.send_text(&text)?;
        Ok(rid)
    }

    pub fn request(&mut self, method: &str, params: Value, timeout: Duration) -> io::Result<Value> {
        let rid = self.send_request(method, params)?;
        self.wait_response(&rid, timeout)
    }

    pub fn wait_response(&mut self, rid: &str, timeout: Duration) -> io::Result<Value> {
        let deadline = Instant::now() + timeout;
        self.ws.set_read_timeout(Some(Duration::from_millis(200)))?;

        loop {
            if Instant::now() >= deadline {
                return Err(io::Error::new(
                    io::ErrorKind::TimedOut,
                    format!("Timed out waiting for RPC response ({rid})"),
                ));
            }
            match self.ws.poll_message()? {
                WsPoll::Timeout => continue,
                WsPoll::Closed(code, reason) => {
                    return Err(io::Error::new(
                        io::ErrorKind::ConnectionAborted,
                        format!("Gateway closed connection ({code:?}): {reason}"),
                    ));
                }
                WsPoll::Text(raw) => {
                    let msg: Value = serde_json::from_str(&raw).map_err(|e| {
                        io::Error::new(io::ErrorKind::InvalidData, format!("Invalid JSON: {e}"))
                    })?;

                    if msg.get("id").and_then(|v| v.as_str()) == Some(rid) {
                        if let Some(err) = msg.get("error") {
                            let err_msg = err
                                .get("message")
                                .and_then(|v| v.as_str())
                                .unwrap_or("Unknown RPC error");
                            return Err(io::Error::new(io::ErrorKind::Other, err_msg.to_string()));
                        }
                        return Ok(msg.get("result").cloned().unwrap_or(Value::Null));
                    }

                    if let Some(ev) = parse_event(&msg) {
                        self.pending_events.push_back(ev);
                    }
                }
            }
        }
    }

    pub fn next_event(&mut self, poll_timeout: Duration) -> io::Result<Option<GatewayEvent>> {
        if let Some(ev) = self.pending_events.pop_front() {
            return Ok(Some(ev));
        }
        self.ws.set_read_timeout(Some(poll_timeout))?;
        match self.ws.poll_message()? {
            WsPoll::Timeout => Ok(None),
            WsPoll::Closed(code, reason) => Err(io::Error::new(
                io::ErrorKind::ConnectionAborted,
                format!("Gateway closed connection ({code:?}): {reason}"),
            )),
            WsPoll::Text(raw) => {
                let msg: Value = serde_json::from_str(&raw).map_err(|e| {
                    io::Error::new(io::ErrorKind::InvalidData, format!("Invalid JSON: {e}"))
                })?;
                if let Some(ev) = parse_event(&msg) {
                    return Ok(Some(ev));
                }
                // Late/async RPC responses without a caller waiting are ignored safely.
                Ok(None)
            }
        }
    }

    pub fn close(&mut self) {
        let _ = self.ws.send_close();
    }
}

fn parse_event(msg: &Value) -> Option<GatewayEvent> {
    if msg.get("method").and_then(|v| v.as_str()) != Some("event") {
        return None;
    }
    let params = msg.get("params")?;
    let event_type = params.get("type")?.as_str()?.to_string();
    let payload = params.get("payload").cloned().unwrap_or(Value::Null);
    Some(GatewayEvent {
        event_type,
        payload,
    })
}
