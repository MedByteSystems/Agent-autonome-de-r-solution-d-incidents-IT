import getpass
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener

from argon2 import PasswordHasher

if __name__ == "__main__" and "--test-relais" in sys.argv:
    os.environ["AIMS_DATA"] = str(Path(__file__).resolve().parent / "data" / "recette_relais")
    os.environ["API_URL"] = "http://127.0.0.1:8765"
    print("Recette du relais local · dossiers de test séparés")

import db


def main():
    for port in (8765,8501):
        with socket.socket() as check:
            check.settimeout(.5)
            if check.connect_ex(("127.0.0.1",port)) == 0:
                raise SystemExit(f"Le port local {port} est déjà occupé. Fermez l’ancienne instance AIMS avant de démarrer cette version.")
    db.init()
    if not db.run("select name from users where role='ADMIN'"):
        name = input("Identifiant du premier administrateur : ").strip()
        password = getpass.getpass("Mot de passe (10 caractères minimum) : ")
        if not name or len(password)<10:
            raise SystemExit("Identifiant ou mot de passe trop court.")
        db.run("insert into users values(:n,:h,'ADMIN',1)", n=name,h=PasswordHasher().hash(password))
    children = []

    def launch(args):
        process = subprocess.Popen([sys.executable,*args],cwd=db.BASE)
        children.append(process)
        return process

    try:
        if "--test-relais" in sys.argv:
            backend = launch(["test_relais_503.py"])
        else:
            backend = launch(["-m","uvicorn","api:app","--host","127.0.0.1","--port","8765"])
        local = build_opener(ProxyHandler({}))
        for _ in range(100):
            if backend.poll() is not None:
                raise RuntimeError("Le démarrage de l’API locale a échoué.")
            try:
                with local.open("http://127.0.0.1:8765/docs",timeout=1):
                    break
            except OSError:
                time.sleep(.3)
        else:
            raise RuntimeError("L’API locale est inaccessible.")
        launch(["monitor.py"])
        launch(["-m","streamlit","run","interface.py","--server.address","127.0.0.1","--server.port","8501"])
        while all(p.poll() is None for p in children):
            time.sleep(.5)
    except KeyboardInterrupt:
        pass
    finally:
        for process in reversed(children):
            if process.poll() is None:
                process.terminate()
        for process in children:
            process.wait()


if __name__=="__main__":
    main()
