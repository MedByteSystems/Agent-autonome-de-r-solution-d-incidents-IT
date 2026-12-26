"""Parcours Streamlit et redémarrage d’un vrai serveur AIMS sur un port local temporaire."""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import httpx


def check(folder):
    from streamlit.testing.v1 import AppTest
    import api
    import db

    db.init()
    secret = "mot-de-recette-local"
    for name,role in (("admin","ADMIN"),("alice","USER"),("tech","TECHNICIAN")):
        db.run("insert into users values(:u,:h,:r,1)",u=name,h=api.hasher.hash(secret),r=role)

    with socket.socket() as free:
        free.bind(("127.0.0.1",0))
        port = free.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=base,trust_env=False,timeout=30) as local:
        def start():
            p=subprocess.Popen([sys.executable,"-m","uvicorn","api:app","--host","127.0.0.1","--port",str(port),
                                "--log-level","warning"],cwd=db.BASE)
            end=time.monotonic()+15
            while p.poll() is None and time.monotonic()<end:
                try:
                    if local.get("/docs").status_code==200:
                        return p
                except httpx.RequestError:
                    pass
                time.sleep(.12)
            stop(p)
            raise RuntimeError("API de recette inaccessible.")

        def stop(p):
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=30)

        def forward(method,url,**kw):
            assert url.startswith("http://127.0.0.1:8765/")
            kw.pop("trust_env",None)
            return local.request(method,url.removeprefix("http://127.0.0.1:8765"),**kw)

        def wait_status(ident,status):
            end=time.monotonic()+40
            while time.monotonic()<end:
                row=db.get(ident)
                if row["status"]==status:
                    return row
                if row["status"]=="FAILED":
                    raise AssertionError(row["data"].get("erreur"))
                time.sleep(.1)
            raise AssertionError((status,db.get(ident)["status"]))

        def ui():
            return AppTest.from_file(str(db.BASE / "interface.py"),default_timeout=25)

        def ok(page):
            assert not list(page.exception), [e.message for e in page.exception]
            assert not list(page.error), [e.value for e in page.error]
            assert len(page.get("json"))==0
            return page

        def element(page,field,label):
            return next(e for e in getattr(page,field) if e.label==label)

        def click(page,label):
            element(page,"button",label).click()
            return ok(page.run())

        def login(name):
            page=ok(ui().run())
            element(page,"text_input","Identifiant").input(name)
            element(page,"text_input","Mot de passe").input(secret)
            return click(page,"Se connecter")

        def go(page,label):
            page.sidebar.radio[0].set_value(label)
            return ok(page.run())

        proc=start()
        try:
            with patch("httpx.request",side_effect=forward):
                tech=login("tech")
                go(tech,"Supervision")
                click(tech,"Arrêter le service HTTP témoin")
                user=login("alice")
                go(user,"Déclarer un incident")
                element(user,"selectbox","Catégorie").select("Service")
                element(user,"text_area","Qu’observez-vous sur ce PC ?").input("Le service HTTP témoin AIMS ne répond plus.")
                click(user,"Créer le dossier")
                ident=db.run("select id from incidents where owner='alice'")[0]["id"]
                wait_status(ident,"WAITING_APPROVAL")
                click(user,"Actualiser")
                assert not {"Intervenir manuellement","Autoriser la correction automatique"} & {b.label for b in user.button}
                go(tech,"Supervision")
                assert any(m.label=="À approuver" and int(m.value)>=1 for m in tech.metric)
                click(tech, "Consulter ce dossier")
                assert tech.session_state["opened_case"] == ident
                assert "Décision du technicien" in [m.value for m in tech.subheader]

                # Même dossier et décision après l’arrêt effectif du processus API.
                stop(proc)
                proc=start()
                click(tech,"Actualiser")
                click(tech,"Autoriser la correction automatique")
                row=wait_status(ident,"RESOLVED")
                assert row["data"]["apres"]["reseau"]["mesures"]["service_local"]["code"]==200
                click(tech,"Actualiser")
                assert any("résolu" in m.value for m in tech.success)
                click(user,"Actualiser")
                assert any("résolu" in m.value for m in user.markdown)
                admin=login("admin")
                go(admin,"Historique et mémoire")
                assert admin.dataframe
                click(admin,"Consulter les mesures, l’intervention et le résultat")
                assert admin.session_state["opened_case"] == ident
                go(admin,"Audit")
                assert admin.dataframe
                click(admin,"Ouvrir le dossier de cet événement")
                assert admin.session_state["opened_case"] == ident
                for section in ("Comptes","Monitoring","Supervision"):
                    go(admin,section)
                go(admin,"Monitoring")
                assert any("automatiquement" in e.label for e in admin.selectbox)
                click(admin,"Enregistrer les réglages")
                assert db.settings()["site_suivi"]==""
                go(user,"Déclarer un incident")
                element(user,"selectbox","Catégorie").select("Application")
                symptom="L’application de dessin ne charge plus le document témoin."
                element(user,"text_area","Qu’observez-vous sur ce PC ?").input(symptom)
                click(user,"Créer le dossier")
                manual=db.run("select id from incidents where description=:s",s=symptom)[0]["id"]
                wait_status(manual,"WAITING_APPROVAL")
                go(tech,"Historique et mémoire")
                element(tech,"text_input","Rechercher un symptôme, un nom ou un dossier").input("document témoin")
                ok(tech.run())
                click(tech,"Consulter les mesures, l’intervention et le résultat")
                click(tech,"Intervenir manuellement")
                wait_status(manual,"MANUAL_IN_PROGRESS")
                click(tech,"Actualiser")
                element(tech,"text_area","Intervention réellement effectuée").input("Ouverture du document de référence.")
                element(tech,"text_area","Contrôle effectué et résultat observé").input("L’ouverture échoue encore.")
                element(tech,"radio","Résultat du contrôle").set_value("Non résolu")
                click(tech,"Enregistrer le résultat")
                assert db.get(manual)["status"]=="UNRESOLVED"
                click(tech,"Prendre en charge manuellement")
                click(tech,"Relever à nouveau les mesures")
                element(tech,"text_input","Cause constatée pendant l’intervention (si établie)").input("Profil local endommagé.")
                element(tech,"text_area","Intervention réellement effectuée").input("Restauré le profil.")
                element(tech,"text_area","Contrôle effectué et résultat observé").input("Le document s’ouvre avec l’utilisateur.")
                element(tech,"radio","Résultat du contrôle").set_value("Résolu")
                click(tech,"Enregistrer le résultat")
                assert db.get(manual)["data"]["resolution"]["cause_confirmee"]=="Profil local endommagé."
                print("OK interface utilisateur, décision technicien, suivi manuel, vues administrateur et liens audit/historique.")
                print("OK processus API relancé avec approbation en attente, anciens comptes et correction unique vérifiée.")
        finally:
            stop(proc)
            db.engine.dispose()


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="aims-interface-") as folder:
        os.environ.update(AIMS_DATA=folder,GEMINI_API_KEY="",GROQ_API_KEY="",AIMS_LLM_PROVIDER="gemini")
        check(Path(folder))
