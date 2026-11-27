import os, socket, threading

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Dashboard base Monday - EGH")
PORT = 8765

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".svg": "image/svg+xml",
}

def handle(conn):
    try:
        data = conn.recv(4096).decode("utf-8", errors="replace")
        line = data.split("\r\n")[0]
        path = line.split(" ")[1] if " " in line else "/"
        if path == "/":
            path = "/dashboard.html"
        fpath = os.path.join(ROOT, path.lstrip("/"))
        if os.path.isfile(fpath):
            ext = os.path.splitext(fpath)[1]
            ctype = MIME.get(ext, "application/octet-stream")
            with open(fpath, "rb") as f:
                body = f.read()
            header = f"HTTP/1.1 200 OK\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
            conn.sendall(header.encode() + body)
        else:
            msg = b"404 Not Found"
            conn.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 13\r\nConnection: close\r\n\r\n" + msg)
    except Exception:
        pass
    finally:
        conn.close()

sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
sock.bind(("0.0.0.0", PORT))
sock.listen(5)
print(f"Serving {ROOT} on http://localhost:{PORT}")

while True:
    conn, _ = sock.accept()
    threading.Thread(target=handle, args=(conn,), daemon=True).start()
