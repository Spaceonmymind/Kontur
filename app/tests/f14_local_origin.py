"""Static HTTP origin for an internal, no-egress browser test network."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Origin(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/robots.txt":
            body = b"User-agent: *\nAllow: /\n"
            content_type = "text/plain"
        elif self.path == "/evidence":
            body = (
                "<!doctype html><html lang='ru'><title>Локальный тест</title>"
                "<h1>Синтетическое исследование</h1>"
                "<p>КОНТУР: контрольная цитата локального источника.</p></html>"
            ).encode()
            content_type = "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 80), Origin).serve_forever()
