"""LangGraph par dossier et par révision. Les décisions humaines sont persistées dans SQLite."""
import ipaddress
import json
import re
from typing import TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

import db
import investigation
import knowledge
import probes
import providers
from evidence_match import fingerprint, historical_plan
from diagnostic import Plan, auto_option, classify, complementary_checks, confirmed_plan, facts, fallback_plan, values
from network_checks import local_service, restore_test_site
from windows_actions import start_spooler


class State(TypedDict):
    id: str
    revision: int
    data: dict


def profile(incident):
    if incident.get("data",{}).get("profil"):
        return incident["data"]["profil"]
    if incident["kind"] != "Autre":
        return incident["kind"]
    message = incident["description"].casefold()
    for kind, pattern in [
        ("Réseau", r"wi-?fi|internet|dns|https?://|www\.|connexion réseau|site web|site internet"),
        ("Impression", r"imprim|spooler"), ("Audio", r"audio|haut[- ]parleur|microphone|\bmuet\b|\bsonore\b|\b(?:de|du|le|aucun|sans) son\b|\bentend(?:s|re)?\b|écouteurs?"),
        ("Mise à jour", r"windows update|mise à jour"), ("Matériel", r"pilote|usb|périphérique"),
        ("CPU", r"\bcpu\b|processeur"), ("RAM", r"\bram\b|mémoire"), ("Disque", r"disque|espace libre"),
        ("Application", r"\.exe\b|application|plantage"), ("Sécurité",r"antivirus|defender|sécurité"),
        ("Service",r"service (?:http|aims|témoin)"), ("Windows",r"windows|écran bleu"),
    ]:
        if re.search(pattern, message):
            return kind
    return "Autre"


def measure(incident, service, only=None):
    readings=probes.collect(service,profile(incident),incident["description"],only)
    option=incident.get("data",{}).get("option",{})
    if option.get("action")=="START_APPROVED_SERVICE" and "systeme" in readings:
        try:
            sample=investigation.read("service_windows",option["cible"],incident,service)
            readings["systeme"].setdefault("mesures",{}).update(sample["mesures"])
        except (OSError,ValueError,probes.psutil.Error):
            pass
    return readings


def signature_for(incident, agents, settings):
    return fingerprint({**incident, "kind": profile(incident)}, agents, settings)


def verify_action(option, before, after):
    action = option.get("action")
    if action == "RESTART_DEMO":
        value = values(after, "reseau").get("service_local", {})
        return (value.get("accessible") is True,
                f"Contrôle du service AIMS : HTTP {value.get('code', 'indisponible')}, identité "
                + ("confirmée." if value.get("accessible") else "non confirmée."))
    if action=="START_APPROVED_SERVICE":
        svc=values(after,"systeme").get("service_interroge",{})
        ok=svc.get("service")==option["cible"] and svc.get("etat")=="running"
        return ok, ("Service en fonctionnement. Vérifier le symptôme initial." if ok else "Démarrage non confirmé.")
    if action == "UNMUTE_OUTPUT":
        info = values(after,"systeme").get("sortie_audio",{})
        ok = info.get("identifiant") == option["cible"] and info.get("muet") is False
        return ok, ("Mode muet désactivé. Confirmer que le son est audible." if ok else "Rétablissement du son non confirmé.")
    if action == "START_SPOOLER":
        entries = values(after,"systeme").get("services",[])
        running = any(entry["service"] == "Spooler" and entry["etat"] == "running" for entry in entries)
        return running, ("Le spouleur fonctionne. Faire confirmer une impression réelle." if running
                         else "Le contrôle ne confirme pas le fonctionnement du spouleur.")
    if action == "STOP_DEMO":
        previous, current = values(before, "systeme"), values(after, "systeme")
        if current.get("cpu") is None or previous.get("cpu") is None:
            return False, "Mesures du CPU indisponibles."
        try:
            same = probes.psutil.Process(option["pid"])
            alive = same.create_time() == option["creation"] and same.is_running() and same.status() != probes.psutil.STATUS_ZOMBIE
        except probes.psutil.NoSuchProcess:
            alive = False
        except (probes.psutil.AccessDenied, KeyError):
            return False, "Identité du processus témoin non vérifiable."
        success = not alive and current.get("demo_pid") is None and current["cpu"] < previous["cpu"]
        return success, f"CPU total de {previous['cpu']} % à {current['cpu']} %. " + (
            "Charge témoin arrêtée." if current.get("demo_pid") is None else "Charge témoin toujours active.")
    if action == "RESTORE_TEST_HOST":
        net = values(after, "reseau")
        site = net.get("cible", {})
        addresses = [ipaddress.ip_address(ip) for ip in site.get("adresses", [])]
        public = bool(addresses) and all(ip.is_global and not ip.is_multicast for ip in addresses)
        ok = (site.get("site") == option.get("cible") and net.get("hosts", {}).get("etat") == "lu"
              and not net["hosts"]["entrees"] and public and site.get("https") is True
              and 200 <= (site.get("code") or 0) < 400)
        return ok, f"Fichier hosts : {net.get('hosts', {}).get('etat', 'non lu')}. Résolution : {', '.join(site.get('adresses', [])) or 'indisponible'}. HTTPS : {site.get('code', 'indisponible')}."
    return False, "Ce symptôme nécessite un contrôle documenté par le technicien."


def execute_once(service, incident, state):
    ticket = state["ticket"]
    option = state["option"]
    choice = db.run("""select r.choice,u.active,u.role from reviews r join users u on u.name=r.actor
                       where ticket=:t and incident=:i and revision=:v""",
                    t=ticket, i=incident["id"], v=incident["revision"])
    if not choice or choice[0] != {"choice": "auto", "active": 1, "role": "TECHNICIAN"}:
        return {"effectue": False, "texte": "Autorisation technique absente ou expirée."}
    if not db.run("insert or ignore into executions values(:t,:i,:d)", t=ticket, i=incident["id"],
                  d=db.dump({"effectue": None, "texte": "Exécution réservée ; contrôle de l’état requis."})):
        return json.loads(db.run("select result from executions where ticket=:t", t=ticket)[0]["result"])
    try:
        action = option["action"]
        if action == "STOP_DEMO":
            proc = probes.load_process()
            if proc is None or proc.pid != option["pid"] or proc.create_time() != option["creation"]:
                raise ValueError("Identité du processus modifiée depuis l’approbation.")
            proc.terminate()
            proc.wait(timeout=4)
            message = "Processus témoin arrêté."
        elif action == "RESTART_DEMO":
            with service.lock:
                if local_service(service)["accessible"]:
                    raise ValueError("Le service répond déjà. Redémarrage devenu inutile.")
                service.stop()
                service.start()
            message = "Service HTTP témoin relancé."
        elif action=="START_APPROVED_SERVICE":
            from windows_actions import start_service
            message=start_service(option["cible"])
        elif action == "UNMUTE_OUTPUT":
            from audio_windows import unmute
            message = unmute(option["cible"])
        elif action == "START_SPOOLER":
            message = start_spooler()
        elif action == "RESTORE_TEST_HOST":
            message = restore_test_site(option["empreinte"])
        else:
            raise ValueError("Action non implémentée.")
        result = {"effectue": True, "texte": message}
    except (OSError, ValueError, RuntimeError, probes.psutil.Error) as exc:
        result = {"effectue": False, "texte": str(exc)[:300] or type(exc).__name__}
    db.run("update executions set result=:d where ticket=:t", t=ticket, d=db.dump(result))
    return result


def build(service, saver):
    graph = StateGraph(State)

    def persist(s, d, status, event, detail, tag):
        db.save(s["id"], s["revision"], status, d, event, detail, f"{d.get('tentative', 1)}:{tag}")
        return {"data": d}

    def lookup(s):
        row = db.get(s["id"])
        d = dict(s.get("data") or {})
        d["tentative"] = d.get("tentative", 0) + 1
        for key in ("accord", "execution", "apres", "succes", "ticket", "reply", "resolution", "erreur_llm", "modele", "intervention_anterieure","question","investigation","limite_investigation","tentatives_llm","modele_orientation"):
            d.pop(key, None)
        d["profil"] = profile(row)
        d["memoire"] = knowledge.lookup({**row,"profil":d["profil"]})
        d["precedents"] = [m["id"] for m in d["memoire"]]
        d["seuils"] = db.settings()
        d["indices"] = {}
        d["reutilise"] = None
        n = len(d["memoire"])
        return persist(s, d, "DIAGNOSING", "Recherche dans la mémoire",
                       f"{n} dossier(s) résolu(s) similaire(s) avant la collecte.", "lookup")

    def confirm(s):
        d = dict(s["data"])
        row = db.get(s["id"])
        d["indices"] = measure(row, service, knowledge.candidate_agents(d["memoire"]))
        sig = signature_for(row, d["indices"], d["seuils"])
        if sig and sig.get("code") not in {"boucle_non_attribuee","pression_memoire","hosts_temoin","hosts_blocage"}:
            d["reutilise"] = next((m["id"] for m in d["memoire"] if m["signature"] == sig and m["meme_categorie"]), None)
        detail = ("La preuve actuelle confirme le précédent. Vérification ciblée suffisante." if d["reutilise"]
                  else "Le précédent ne suffit pas à confirmer la cause. Collecte complémentaire.")
        return persist(s, d, "DIAGNOSING", "Comparaison au précédent", detail, "confirm")

    def collect(s):
        d = dict(s["data"])
        missing = set(probes.AGENTS) - set(d["indices"])
        d["indices"] = {**d["indices"], **measure(db.get(s["id"]), service, missing)}
        summary = ", ".join(f"{k} {v['statut'].lower()}" for k,v in d["indices"].items())
        return persist(s, d, "DIAGNOSING", "Collecte terminée", summary, "collect")

    def provider_error(exc):
        if isinstance(exc,ValueError):
            if str(exc) in {"Clé API absente","Fournisseur inconnu","Nom du modèle invalide","Réponse Gemini sans texte structuré"}:
                return str(exc)
            return "Réponse ou configuration incompatible avec le format attendu."
        return f"HTTP {exc.response.status_code}" if isinstance(exc,httpx.HTTPStatusError) else type(exc).__name__

    def analyze(s):
        with providers.trace_calls() as attempts:
            return analyze_with_trace(s, attempts)

    def analyze_with_trace(s, attempts):
        d = dict(s["data"])
        d["tentatives_llm"] = attempts
        row = db.get(s["id"])
        scoped = {**row,"kind":d["profil"]}
        if not d["reutilise"] and not classify(scoped,d["indices"],d["seuils"]):
            investigation.investigate(row,service,d)
        scoped["kind"]=d["profil"]
        d["signature"] = sig = fingerprint(scoped, d["indices"], d["seuils"])
        direct = classify({**row, "kind": d["profil"]}, d["indices"], d["seuils"])
        option = auto_option(direct, d["indices"])
        d["option"] = option
        if d["reutilise"]:
            old = next(m for m in d["memoire"] if m["id"] == d["reutilise"])
            plan = confirmed_plan(direct, d["indices"]) if direct else historical_plan(old, sig)
            d["origine"] = "Mémoire confirmée par une mesure actuelle"
            d["intervention_anterieure"] = old["resolution"]
        elif direct:
            # Cause directement étayée. La règle donne la priorité à une preuve reproductible.
            plan = confirmed_plan(sig, d["indices"])
            d["origine"] = "Constat établi par les mesures locales"
            options = complementary_checks(sig, d["indices"])
            if options:
                packet = facts({**row,"profil":d["profil"]}, d["indices"], d["seuils"], d["memoire"])
                packet.update(constat_etabli=plan["cause"], plan_initial=plan["etapes_technicien"], controles_possibles=options)
                schema = {"type":"object","properties":{"controles":{"type":"array",
                          "items":{"type":"string","enum":list(options)}}},"required":["controles"]}
                try:
                    model, content = providers.refine_verified(packet, schema)
                    choices = json.loads(content)["controles"]
                    if not isinstance(choices,list) or any(not isinstance(k,str) or k not in options for k in choices):
                        raise ValueError("Contrôle non proposé.")
                    plan["controles_complementaires"] = [options[k] for k in dict.fromkeys(choices)][:2]
                    d["modele"] = model
                    d["origine"] += " · Plan relu par le modèle"
                except (IndexError, KeyError, ValueError, TypeError, httpx.HTTPError) as exc:
                    d["erreur_llm"] = provider_error(exc)
        else:
            d["origine"] = "Hypothèse du modèle à confirmer par le technicien"
            try:
                packet = facts({**row,"profil":d["profil"]}, d["indices"], d["seuils"], d["memoire"])
                from diagnostic import clean_for_model
                packet["investigation"]=clean_for_model(d.get("investigation",[]))
                if d.get("motif_reanalyse"):
                    from diagnostic import clean_for_model
                    packet["suivi_technicien"] = clean_for_model({"motif":d["motif_reanalyse"], "dernier_resultat":d.get("derniere_intervention")})
                indexed=investigation.evidence_index(packet["observations"],d.get("profil","Autre"))
                packet["references_mesurees"]=indexed
                model, content = providers.diagnose(packet, Plan.model_json_schema())
                plan = Plan.model_validate_json(content).model_dump()
                plan["preuves"]=[indexed[k] for k in dict.fromkeys(plan["preuves"]) if k in indexed][:8]
                if not plan["preuves"]:
                    plan["incertitude"]="Aucune mesure citée ne confirme la cause proposée. "+plan["incertitude"]
                d["modele"] = model
            except (IndexError, KeyError, ValueError, TypeError, httpx.HTTPError) as exc:
                d["erreur_llm"] = provider_error(exc)
                d["origine"] = "Procédure locale de collecte complémentaire"
                plan = fallback_plan({**row,"kind":d["profil"]}, d["indices"])
        if direct or d["reutilise"]:
            d.pop("question",None)
        elif not d.get("question") and d["profil"]=="Autre" and not d.get("investigation"):
            d["question"]="Quelle opération échoue, dans quelle application, et quel message apparaît ?"
        plan["action"] = option["action"]
        d["plan"] = plan
        d["action"] = option["action"]
        d["ticket"] = f"{s['id']}:{s['revision']}:{d['tentative']}"
        return persist(s, d, "PLANNING", "Diagnostic proposé", d["origine"] + " · " + plan["cause"], "plan")

    def review(s):
        d = dict(s["data"])
        reply = interrupt({"ticket": d["ticket"]})
        d["reply"] = reply
        d["accord"] = reply["choice"]
        return {"data": d}

    def manual(s):
        d = dict(s["data"])
        return persist(s, d, "MANUAL_IN_PROGRESS", "Intervention manuelle ouverte",
                       "Le technicien consignera son intervention et son contrôle.", "manual")

    def refuse(s):
        d = dict(s["data"])
        return persist(s, d, "REFUSED", "Intervention refusée", d["reply"]["note"], "refuse")

    def act(s):
        d = dict(s["data"])
        persist(s, d, "EXECUTING", "Exécution autorisée", d["option"]["motif"], "act")
        d["execution"] = execute_once(service, db.get(s["id"]), d)
        return persist(s, d, "VERIFYING", "Résultat de l’exécution", d["execution"]["texte"], "execute")

    def verify(s):
        d = dict(s["data"])
        sig = d["signature"]
        d["apres"] = measure(db.get(s["id"]), service, {sig["agent"]})
        ok, control = verify_action(d["option"], d["indices"], d["apres"])
        d["confirmation_utilisateur_requise"] = bool(ok and d["option"]["action"] in {"START_SPOOLER","UNMUTE_OUTPUT","START_APPROVED_SERVICE"})
        d["succes"] = ok
        d["controle"] = control
        d["cycles"] = [*d.get("cycles", []), {"tentative":d["tentative"],"action":d["action"],
                         "execution":d["execution"], "succes":ok,"controle":control,"date":db.now(),
                         "avant":d["indices"], "apres":d["apres"]}]
        if d["confirmation_utilisateur_requise"]:
            return persist(s, d, "MANUAL_IN_PROGRESS", "Confirmation par l’utilisateur demandée", control, "verify")
        if ok:
            did = d["execution"]["effectue"]
            d["resolution"] = {"mode": "automatique" if did else "état rétabli observé",
                               "resultat":"résolu", "acteur":d["reply"]["actor"], "date":db.now(),
                               "intervention":d["execution"]["texte"], "controle":control,
                               "cause_confirmee":d["plan"]["cause"] if did else ""}
        status = "RESOLVED" if ok else ("ESCALATED" if d["tentative"] >= 2 else "DIAGNOSING")
        return persist(s, d, status, "Vérification réussie" if ok else "Vérification en échec", control, "verify")

    for name, fn in (("memoire",lookup),("confirmation",confirm),("collecte",collect),("diagnostic",analyze),
                     ("decision",review),("manuel",manual),("refus",refuse),("action",act),("verification",verify)):
        graph.add_node(name, fn)
    graph.add_edge(START, "memoire")
    graph.add_conditional_edges("memoire", lambda s: "confirmation" if knowledge.candidate_agents(s["data"]["memoire"]) else "collecte")
    graph.add_conditional_edges("confirmation", lambda s: "diagnostic" if s["data"]["reutilise"] else "collecte")
    graph.add_edge("collecte", "diagnostic")
    graph.add_edge("diagnostic", "decision")
    graph.add_conditional_edges("decision", lambda s: {"auto":"action","manual":"manuel","refuse":"refus"}[s["data"]["accord"]])
    graph.add_edge("action", "verification")
    graph.add_conditional_edges("verification", lambda s: END if s["data"]["succes"] or s["data"]["tentative"] >= 2 else "memoire")
    graph.add_edge("manuel", END)
    graph.add_edge("refus", END)
    return graph.compile(checkpointer=saver)
