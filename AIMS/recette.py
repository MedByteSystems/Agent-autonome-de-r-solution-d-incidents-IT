"""Recette locale isolée : API, SQLite, LangGraph et service HTTP réels. Fixtures Windows et fournisseur IA."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch


def legacy_data(folder):
    """Créer une petite base v2 fictive, y compris une décision en attente."""
    with sqlite3.connect(folder / "aims.db") as connection:
        connection.executescript("""
            create table incidents(id text primary key,owner text,kind text,description text,source text,status text,
                                   created text,data text default '{}',assignee text);
            create table audit(time text,actor text,event text,incident text);
            create table users(name text primary key, hash text, role text, active integer default 1);
            create table decisions(id text primary key,actor text,decision text);
            insert into audit values('2025-01-01','AIMS','RESOLVED','archive');
            insert into incidents values('archive','alice','Service','Ancien service','MANUAL','RESOLVED',
                '2025-01-01','{"succes":true,"execution":"Service historique relancé"}',null);
            insert into incidents values('ancien','alice','Autre','Ancien ticket à reprendre','MANUAL','WAITING_APPROVAL',
                '2025-01-01','{"tentative":1,"plan":{"cause":"Ancienne analyse"}}',null);
            insert into decisions values('ancien-1','tech','approve');
        """)
    connection.close()


class Session:
    def __init__(self, client, tokens):
        self.client = client
        self.tokens = tokens

    def request(self, method, path, who, data=None, expected=200):
        resp = self.client.request(method, path, headers=self.tokens.get(who,{}), json=data)
        assert resp.status_code == expected, (method,path,resp.status_code,resp.text[:220])
        return resp.json()

    def create(self, kind, desc):
        return self.request("POST","/incidents","alice",{"kind":kind,"description":desc})

    def choose(self, row, choice, who="tech", note="", expected=200):
        return self.request("POST","/incidents/"+row["id"]+"/decision",who,
                            {"ticket":row["data"]["ticket"],"revision":row["revision"],
                             "choice":choice,"note":note},expected)

    def finish(self, row, ok, intervention, verification, who="tech", expected=200, cause=""):
        return self.request("POST","/incidents/"+row["id"]+"/outcome",who,{"revision":row["revision"],
                            "resolved":ok,"intervention":intervention,"verification":verification,"cause_confirmee":cause},expected)


def wait_for(ident, status, attempt=None):
    import db
    limit = time.monotonic() + 50
    while time.monotonic() < limit:
        row = db.get(ident)
        if row["status"] == status and (attempt is None or row["data"].get("tentative") == attempt):
            return row
        if row["status"] == "FAILED":
            raise AssertionError((ident,row["data"].get("erreur")))
        time.sleep(.075)
    raise AssertionError((ident,status,db.get(ident)["status"]))


def run(folder):
    import api
    import db
    import diagnostic
    import network_checks as nc
    import probes
    from fastapi.testclient import TestClient

    db.init()
    assert db.get("ancien")["revision"] == 2 and db.get("ancien")["status"] == "QUEUED"
    assert db.get("archive")["status"] == "RESOLVED"
    assert db.run("select * from archived_runs where incident='ancien'")[0]["revision"] == 1
    db.init()
    assert db.get("ancien")["revision"] == 2
    password = "recette-locale"
    for name,role in [("alice","USER"),("bob","USER"),("tech","TECHNICIAN"),("tech2","TECHNICIAN"),("admin","ADMIN")]:
        db.run("insert into users values(:n,:h,:r,1)", n=name,h=api.hasher.hash(password),r=role)
    print("OK migration v2, conservation des dossiers et invalidation de l’ancienne autorisation")
    hosts = folder / "hosts-fixture"
    initial = b"# fichier fictif\r\n192.0.2.6 intranet.invalid\r\n127.0.0.1 www.google.com # AIMS_TEST\r\n"
    hosts.write_bytes(initial)
    addressed = {"loopback":False,"exception":"0xc0000005","printer":"stopped","offline":False,"print_start":0}
    real_network,real_system,real_logs = probes.network,probes.system,probes.logs

    def network(service,kind,description):
        if kind != "Réseau":
            return real_network(service,kind,description)
        site,control = nc.site_context(description)
        entry = nc.read_hosts(hosts,site)
        blocked = bool(entry["entrees"]) or addressed["loopback"]
        return {"service_local":nc.local_service(service),"hosts":entry,
                "cible":{"site":site,"adresses":["127.0.0.1"] if blocked else ["142.251.150.119"],
                         "etat":"adresse locale" if blocked else "réponse HTTP reçue","https":None if blocked else True,
                         "code":None if blocked else 204},
                "temoin":{"site":control,"https":True,"code":200},
                "configuration_ip":{"interfaces":[{"interface":"Wi-Fi","dns":["192.168.1.1"]}]}}

    def system(kind,description):
        data = real_system("Autre",description) if kind == "Impression" else real_system(kind,description)
        if kind == "Impression":
            data["services"]=[{"service":"Spooler","etat":addressed["printer"]}]
        if kind=="Audio" and "mute" in addressed:
            data["sortie_audio"]={"etat":"lu","sortie":"Casque de recette","identifiant":"sortie-test","muet":addressed["mute"],"volume_pct":25}
        return data

    def logs(kind):
        if kind != "Application":
            return real_logs(kind)
        return {"Application":{"etat":"lu","evenements":[{"id":"1000","AppName":"dessin.exe",
                "ModuleName":"profil.dll","ExceptionCode":addressed["exception"]}]}}

    def restore(digest):
        with hosts.open("r+b") as stream:
            nc.comment_test_entry(stream,digest)
        return "Ligne de test neutralisée dans le fichier temporaire."

    def start_printer():
        addressed["print_start"] += 1
        addressed["printer"] = "running"
        return "Démarrage du spouleur d’impression demandé à Windows."

    def provider(packet,schema):
        if addressed["offline"]:
            raise ValueError("Fournisseur simulé hors ligne")
        plan = diagnostic.fallback_plan({"kind":packet["categorie"]},packet["observations"])
        plan.update(cause="Les indices applicatifs sont à comparer au profil utilisé.",
                    incertitude="Vérifier l’hypothèse sur la machine.",action="STOP_DEMO")
        return "fournisseur-de-recette",json.dumps(plan,ensure_ascii=False)

    tokens = {}
    desc = "Le site www.google.com ne s’ouvre plus sur ce PC en Wi-Fi."
    crash = "dessin.exe plante à l’ouverture du profil de dessin."
    with ExitStack() as fake:
        fake.enter_context(patch("probes.network",side_effect=network))
        fake.enter_context(patch("probes.system",side_effect=system))
        fake.enter_context(patch("probes.logs",side_effect=logs))
        fake.enter_context(patch("workflow.restore_test_site",side_effect=restore))
        fake.enter_context(patch("workflow.start_spooler",side_effect=start_printer))
        fake.enter_context(patch("diagnostic.spooler_can_start",return_value=True))
        fake.enter_context(patch("diagnostic.can_comment_test",return_value=True))
        refined = fake.enter_context(patch("providers.refine_verified",return_value=("fournisseur-de-recette",'{"controles":[]}')))
        fake.enter_context(patch("investigation.choose",return_value=("routeur-test",{"demandes":[],"question":""})))
        model = fake.enter_context(patch("providers.diagnose",side_effect=provider))
        with TestClient(api.app) as client:
            session = Session(client,tokens)
            for name in ("alice","bob","tech","tech2","admin"):
                auth = session.request("POST","/auth/login",None,{"name":name,"password":password})
                tokens[name] = {"Authorization":"Bearer "+auth["token"]}
            wait_for("ancien","WAITING_APPROVAL")
            assert not db.run("select ticket from executions where incident='ancien'")
            session.request("GET","/users","alice",expected=403)
            session.request("GET","/audit","tech",expected=403)
            session.request("GET","/users",None,expected=401)
            assert session.request("GET","/incidents/archive","admin")["resolution"]["intervention"]=="Service historique relancé"

            first = session.create("Réseau",desc)
            row = wait_for(first,"WAITING_APPROVAL")
            d = row["data"]
            assert d["signature"]["code"]=="hosts_loopback" and d["action"]=="RESTORE_TEST_HOST"
            assert "hosts" in d["plan"]["cause"] and "changer" not in d["plan"]["cause"].lower()
            assert set(d["indices"]) == set(probes.AGENTS) and hosts.read_bytes()==initial
            packet = refined.call_args.args[0]
            assert packet["observations"]["reseau"]["mesures"]["hosts"]["entrees"] == ["127.0.0.1"]
            assert packet["observations"]["reseau"]["mesures"]["configuration_ip"]["interfaces"][0]["dns"] == ["192.168.1.1"]
            session.request("GET","/incidents/"+first,"bob",expected=403)
            assert "indices" not in session.request("GET","/incidents/"+first,"alice")["data"]
            for role in ("alice","admin"):
                session.choose(row,"auto",who=role,expected=403)
            session.choose(row,"auto")
            session.choose(row,"auto",expected=409)
            resolved = wait_for(first,"RESOLVED")
            assert resolved["data"]["resolution"]["mode"]=="automatique"
            assert hosts.read_bytes() == initial.replace(b"127.0.0.1", b"#27.0.0.1")
            assert len(db.run("select * from executions where incident=:i",i=first))==1

            hosts.write_bytes(initial)
            second = session.create("Réseau",desc)
            row = wait_for(second,"WAITING_APPROVAL")
            assert row["data"]["reutilise"]==first and list(row["data"]["indices"])==["reseau"]
            assert row["data"]["intervention_anterieure"]["controle"]
            session.choose(row,"manual")
            row = wait_for(second,"MANUAL_IN_PROGRESS")
            session.finish(row,True,"Essai","Essai",who="tech2",expected=409)
            session.finish(row,True,"   ","Pas encore contrôlé",expected=409)
            session.finish(row,False,"Vérifié l’entrée locale","La page ne s’ouvre toujours pas.")
            assert wait_for(second,"UNRESOLVED")["data"]["resolution"]["controle"]
            session.request("POST",f"/incidents/{second}/reopen","tech",{"revision":1,"note":"Retester après le correctif ciblé."})
            row=wait_for(second,"WAITING_APPROVAL")
            assert row["revision"]==2
            session.choose(row,"manual")
            row=wait_for(second,"MANUAL_IN_PROGRESS")
            hosts.write_bytes(b"# restauration du fichier temporaire\r\n")
            session.request("POST",f"/incidents/{second}/recheck","tech",{"revision":2})
            assert db.get(second)["data"]["controle_manuel"]["critere_satisfait"] is True
            session.finish(row,True,"Neutralisé la ligne locale avec l’accord de l’utilisateur.","Le site s’ouvre dans le navigateur.")
            admin = session.request("GET","/incidents/"+second,"admin")
            assert admin["archives"][0]["data"]["resolution"]["resultat"]=="non résolu"
            events = session.request("GET","/audit?q=google","admin")
            assert any(e["incident"]==second and e["description"]==desc and "navigateur" in e["detail"] for e in events)
            print("OK signalement réseau, preuve hosts, approbation, correction ciblée, contrôles, droits, audit et archives")

            addressed["loopback"]=True
            third = session.create("Réseau",desc)
            row=wait_for(third,"WAITING_APPROVAL")
            assert row["data"]["memoire"] and not row["data"]["reutilise"] and set(row["data"]["indices"])==set(probes.AGENTS)
            assert row["data"]["signature"]["code"]=="boucle_non_attribuee" and row["data"]["action"]=="EXAMEN"
            session.choose(row,"auto",expected=409)
            session.choose(row,"refuse",note=" ",expected=409)
            session.choose(row,"refuse",note="Le filtrage du site est volontaire.")
            assert wait_for(third,"REFUSED")["data"]["reply"]["note"].startswith("Le filtrage")
            assert not db.run("select ticket from executions where incident=:i",i=third)
            addressed["loopback"]=False
            print("OK précédent non confirmé, collecte complémentaire, confusion DNS évitée et refus motivé")
            hosts.write_bytes(initial)
            with patch("workflow.restore_test_site",return_value="La correction simulée a été tentée."):
                stuck = session.create("Réseau",desc)
                for attempt in (1,2):
                    current = wait_for(stuck,"WAITING_APPROVAL",attempt)
                    session.choose(current,"auto")
                failed = wait_for(stuck,"ESCALATED")
                assert len(failed["data"]["cycles"])==2 and all(not c["succes"] for c in failed["data"]["cycles"])
                assert all(c["avant"] and c["apres"] for c in failed["data"]["cycles"])
                assert len(db.run("select ticket from executions where incident=:i",i=stuck))==2
            print("OK deux échecs mesurés, nouvel accord à chaque essai et dossier escaladé avec ses preuves")

            app_case=session.create("Application",crash)
            row=wait_for(app_case,"WAITING_APPROVAL")
            assert row["data"]["action"]=="EXAMEN" and row["data"]["modele"]=="fournisseur-de-recette"
            assert row["data"]["signature"]["code"]=="erreur_application"
            session.choose(row,"manual")
            row=wait_for(app_case,"MANUAL_IN_PROGRESS")
            session.finish(row,True,"Restauré le profil de dessin depuis sa copie.","Ouverture de deux dessins vérifiée avec l’utilisateur.",cause="Profil de dessin endommagé.")
            count = model.call_count
            repeated=session.create("Application",crash)
            row=wait_for(repeated,"WAITING_APPROVAL")
            assert row["data"]["reutilise"]==app_case and list(row["data"]["indices"])==["logs"] and model.call_count==count
            assert row["data"]["intervention_anterieure"]["cause_confirmee"]=="Profil de dessin endommagé."
            assert any("Restauré le profil" in step for step in row["data"]["plan"]["etapes_technicien"])
            session.choose(row,"refuse",note="L’utilisateur reporte l’intervention.")
            wait_for(repeated,"REFUSED")
            addressed["exception"]="0xc0000409"
            changed=session.create("Application",crash)
            row=wait_for(changed,"WAITING_APPROVAL")
            assert not row["data"]["reutilise"] and model.call_count==count+1 and len(row["data"]["indices"])==4
            addressed["offline"]=True
            offline=session.create("Audio","Le casque émet un grésillement.")
            row=wait_for(offline,"WAITING_APPROVAL")
            assert row["data"]["erreur_llm"] and row["data"]["indices"] and row["data"]["action"]=="EXAMEN"
            addressed["offline"]=False
            print("OK mémoire d’une intervention applicative, contrôle ciblé, indice différent, fournisseur indisponible")

            # Deux investigations différentes transitent par la même déclaration libre.
            def route(packet):
                seen=packet["controles_effectues"]
                if "logiciel de comptabilité" in packet["signalement"]:
                    requests=([{"outil":"erreurs_applications","cible":"","raison":"Rechercher le code du plantage."}] if not seen else
                              [{"outil":"processus","cible":"compta.exe","raison":"Vérifier le processus après lecture des événements."}])
                    if seen:
                        assert seen[0]["releve"]["mesures"]["Application"]
                    return "routeur-test",{"demandes":requests,"question":""}
                return "routeur-test",{"demandes":[],"question":"Quelle opération échoue exactement ?"}
            with patch("investigation.choose",side_effect=route):
                unclear=session.create("Autre","Cela ne marche plus.")
                row=wait_for(unclear,"WAITING_APPROVAL")
                assert row["data"]["question"]
                session.request("POST",f"/incidents/{unclear}/precision","bob",{"revision":1,"note":"Essai."},expected=403)
                session.request("POST",f"/incidents/{unclear}/precision","alice",
                                {"revision":1,"note":"Mon logiciel de comptabilité ferme la fenêtre au démarrage."})
                row=wait_for(unclear,"WAITING_APPROVAL")
                assert row["revision"]==2 and [step["outil"] for step in row["data"]["investigation"]]==["erreurs_applications","processus"]
            print("OK question au déclarant, réponse, choix du journal puis du processus sur les preuves du premier tour")
            def askservice(packet):
                return "routeur-test",{"demandes":[{"outil":"service_windows","cible":"Audiosrv","raison":"Vérifier le service associé."}],"question":""}
            svcstate={"etat":"stopped"}
            def inspect(tool,target,incident,svc):
                assert (tool,target)==("service_windows","Audiosrv")
                return {"statut":"OK","mesures":{"service_interroge":{"service":target,"etat":svcstate["etat"],"demarrage":"automatic"}}}
            def start_named(name):
                assert name=="Audiosrv"
                svcstate["etat"]="running"
                return "Service démarré."
            with patch("investigation.choose",side_effect=askservice),patch("investigation.read",side_effect=inspect),patch("diagnostic.can_start",return_value=True),patch("windows_actions.start_service",side_effect=start_named):
                named=session.create("Autre","La restitution multimédia est indisponible.")
                row=wait_for(named,"WAITING_APPROVAL")
                assert row["data"]["option"]["cible"]=="Audiosrv" and svcstate["etat"]=="stopped"
                session.choose(row,"auto")
                row=wait_for(named,"MANUAL_IN_PROGRESS")
                assert row["data"]["succes"] and svcstate["etat"]=="running"
                session.finish(row,True,"Relu un fichier multimédia.","Lecture confirmée.")
            print("OK mesure paramétrée d’un service, autorisation, démarrage approuvé et contrôle fonctionnel")
            addressed.update(mute=True,offline=True)
            def unmute(target):
                assert target=="sortie-test"
                addressed["mute"]=False
                return "Mode muet désactivé sur la sortie de recette."
            with patch("audio_windows.unmute",side_effect=unmute):
                sound=session.create("Autre","je n entend plus de son sur mon pc")
                row=wait_for(sound,"WAITING_APPROVAL")
                assert row["data"]["profil"]=="Audio" and row["data"]["action"]=="UNMUTE_OUTPUT" and addressed["mute"]
                session.choose(row,"auto")
                row=wait_for(sound,"MANUAL_IN_PROGRESS")
                assert not addressed["mute"] and row["data"]["confirmation_utilisateur_requise"]
                session.finish(row,True,"Effectué un test sonore.","Le son est audible.")
                assert db.get(sound)["status"]=="RESOLVED"
            addressed["offline"]=False
            print("OK phrase originale, mode muet simulé, approbation et confirmation sans fournisseur IA")
            printer=session.create("Impression","Mes pages ne sortent pas sur l’imprimante.")
            row=wait_for(printer,"WAITING_APPROVAL")
            assert row["data"]["action"]=="START_SPOOLER" and addressed["print_start"]==0
            session.choose(row,"auto")
            row=wait_for(printer,"MANUAL_IN_PROGRESS")
            assert addressed["print_start"]==1 and row["data"]["confirmation_utilisateur_requise"]
            session.finish(row,True,"Réalisé un essai d’impression.","Page papier reçue et confirmée par l’utilisateur.")
            assert db.get(printer)["data"]["resolution"]["mode"].startswith("automatique puis")
            print("OK spouleur Windows simulé, reprise contrôlée et résultat papier confirmé par le technicien")

            session.request("POST","/demo/service","tech",{})
            real = session.create("Service","Le service HTTP témoin AIMS de ce PC ne répond plus.")
            row=wait_for(real,"WAITING_APPROVAL")
            assert not api.app.state.service.running() and row["data"]["action"]=="RESTART_DEMO"
        with TestClient(api.app) as client:
            session=Session(client,tokens)
            assert not api.app.state.service.running()
            session.choose(row,"auto")
            row=wait_for(real,"RESOLVED")
            assert row["data"]["apres"]["reseau"]["mesures"]["service_local"]["accessible"] is True
            assert len(db.run("select ticket from executions where incident=:i",i=real))==1
            print("OK arrêt réel du service local, redémarrage du backend, reprise LangGraph, approbation et HTTP 200")
            session.request("POST","/settings","admin",dict(cpu=100,ram=100,disque=100,intervalle=2,consecutives=2,actif=True))
            session.request("POST","/demo/service","tech",{})
            watcher=subprocess.Popen([sys.executable,str(db.BASE / "monitor.py")])
            try:
                end=time.monotonic()+18
                while time.monotonic()<end:
                    rows=db.run("select id from incidents where source='MONITOR' and kind='Service'")
                    if rows:
                        break
                    time.sleep(.1)
                assert len(rows)==1
                wait_for(rows[0]["id"],"WAITING_APPROVAL")
                time.sleep(2.4)
                assert len(db.run("select id from incidents where source='MONITOR' and kind='Service'"))==1
            finally:
                watcher.terminate()
                watcher.wait(timeout=10)
            print("OK surveillance réelle, incident automatique dédupliqué et détection sans réparation silencieuse")


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="aims-recette-") as folder:
        os.environ["AIMS_DATA"]=folder
        os.environ["AIMS_DIAGNOSTIC_SITES"]="www.google.com,www.microsoft.com"
        legacy_data(Path(folder))
        try:
            run(Path(folder))
        finally:
            import db
            db.engine.dispose()
    print("Recette terminée avec succès.")
