"""Application HTTP témoin, exécutée dans un processus distinct."""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

root = Path(sys.argv[1])
token = sys.argv[2]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        if (root / "slow.flag").exists():
            print("WARN délai de test actif", file=sys.stderr, flush=True)
            time.sleep(1.2)
        body = json.dumps({"instance": token}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


with ThreadingHTTPServer(("127.0.0.1", int(sys.argv[3])), Handler) as server:
    print(server.server_port, flush=True)
    print("INFO service démarré", file=sys.stderr, flush=True)
    # Le parent ferme son tube lors de sa sortie, même en cas de fermeture brutale.
    import threading
    def watch_parent():
        sys.stdin.buffer.read()
        server.shutdown()
    threading.Thread(target=watch_parent, daemon=True).start()
    server.serve_forever()
