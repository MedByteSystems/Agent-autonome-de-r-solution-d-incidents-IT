import json
import secrets
import subprocess
import sys
import threading
from pathlib import Path


class LocalService:
    def __init__(self, root):
        self.root = root
        self.process = None
        self.token = secrets.token_hex(20)
        self.port = None
        self.log = root / "service.log"
        self.stopped = root / "service_stopped"
        self.endpoint = root / "service_endpoint.json"
        self.lock = threading.RLock()
        if self.stopped.exists():
            # Un redémarrage du backend pendant une approbation ne répare pas la panne à son insu.
            try:
                self.port = int(self.stopped.read_text())
            except (OSError, ValueError):
                self.port = 0
            self.publish()
        else:
            self.start()

    def record(self, message):
        with self.log.open("a", encoding="utf8") as stream:
            print(message,file=stream)

    def publish(self):
        tmp = self.endpoint.with_suffix(".tmp")
        tmp.write_text(json.dumps({"port":self.port,"instance":self.token}),encoding="ascii")
        tmp.replace(self.endpoint)

    def start(self):
        with self.lock:
            if self.running():
                return
            with self.log.open("ab") as log:
                self.process = subprocess.Popen(
                    [sys.executable,"-X","utf8","-u",str(Path(__file__).with_name("service.py")),
                     str(self.root),self.token,str(self.port or 0)],stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,stderr=log)
            try:
                self.port = int(self.process.stdout.readline())
            except (OSError,ValueError):
                self.close()
                raise RuntimeError("Le service témoin n’a pas démarré. Vérifiez son journal.")
            self.stopped.unlink(missing_ok=True)
            self.publish()
            self.record(f"INFO écoute locale sur le port {self.port}")

    def running(self):
        return self.process is not None and self.process.poll() is None

    def stop(self):
        with self.lock:
            self.stopped.write_text(str(self.port or 0))
            self.close()

    def close(self):
        with self.lock:
            if self.process is None:
                return
            try:
                self.process.stdin.close()
            except OSError:
                pass
            try:
                self.process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                self.process.wait(timeout=4)
            self.process.stdout.close()
            self.process = None
            self.record("INFO arrêt du service témoin")

