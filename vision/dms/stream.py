"""Live MJPEG stream of the annotated view, for a Pi without a screen.

    python main.py --stream 8080   ->  open http://<pi-address>:8080 in any browser
"""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2

PAGE = b"""<!doctype html><html><head><meta name=viewport content="width=device-width">
<title>Driver Monitor</title><style>body{margin:0;background:#111;color:#ddd;font-family:sans-serif}
img{width:100%;max-width:1000px;display:block;margin:auto}</style></head>
<body><img src="/stream.mjpg"></body></html>"""


class FrameStreamer:
    def __init__(self, port: int, quality: int = 70):
        self.quality = quality
        self._jpg = None
        self._cond = threading.Condition()
        streamer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == "/":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(PAGE)
                    return
                if self.path != "/stream.mjpg":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                try:
                    while True:
                        with streamer._cond:
                            streamer._cond.wait(timeout=2.0)
                            jpg = streamer._jpg
                        if jpg is None:
                            continue
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpg))
                        self.wfile.write(jpg + b"\r\n")
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def push(self, img):
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, self.quality])
        if ok:
            with self._cond:
                self._jpg = buf.tobytes()
                self._cond.notify_all()

    def close(self):
        self.server.shutdown()
