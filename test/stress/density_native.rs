// Single-threaded loopback-only baseline for trusted static responses.
use std::io::{Read, Write};
use std::net::TcpListener;
use std::time::Duration;
fn main() {
    let args: Vec<_> = std::env::args().collect();
    let n: usize = args[2].parse().unwrap();
    let routes: Vec<_> = (0..n).map(|i| format!("density-{i:03}")).collect();
    let socket = TcpListener::bind(format!("127.0.0.1:{}", args[1])).unwrap();
    for conn in socket.incoming() {
        let mut conn = conn.unwrap();
        conn.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
        let mut buf = [0; 4096];
        let mut end = 0;
        while end < buf.len() && !buf[..end].ends_with(b"\r\n\r\n") {
            let Ok(n) = conn.read(&mut buf[end..]) else {
                break;
            };
            if n == 0 {
                break;
            }
            end += n;
        }
        if let Some(body) = std::str::from_utf8(&buf[..end])
            .ok()
            .and_then(|s| s.split_whitespace().nth(1))
            .and_then(|p| p.strip_prefix('/'))
            .and_then(|s| s.parse::<usize>().ok())
            .and_then(|i| routes.get(i))
        {
            let _ = write!(
                conn,
                "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                body.len(),
                body
            );
        }
    }
}
