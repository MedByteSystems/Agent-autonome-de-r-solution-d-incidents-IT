"""Signatures d'observations reproductibles pour la mémoire des interventions."""
import re

from diagnostic import classify, values
from network_checks import reported_sites


def fingerprint(incident, agents, settings):
    signature = classify(incident, agents, settings)
    if signature:
        return signature
    kind = incident["kind"]
    system = values(agents, "systeme")
    symptoms = incident["description"].casefold()
    # Observation only. Never apply a remediation for a possible filtering rule.
    if kind == "Réseau":
        network = values(agents, "reseau")
        target = network.get("cible", {})
        host = target.get("site")
        answers = set(target.get("adresses", []))
        entries = set(network.get("hosts", {}).get("entrees", []))
        if (host and host in reported_sites(incident["description"])
                and answers == entries == {"0.0.0.0"}):
            return {"agent": "reseau", "code": "hosts_blocage",
                    "cible": host, "valeur": "0.0.0.0"}
    if kind == "Application":
        for event in values(agents,"logs").get("Application",{}).get("evenements",[]):
            app = event.get("AppName") or event.get("FaultingApplicationName")
            if app and app.casefold().removesuffix(".exe") in symptoms and event.get("ExceptionCode"):
                return {"agent":"logs","code":"erreur_application","cible":app.casefold(),
                        "valeur":event["ExceptionCode"] + "/" + event.get("ModuleName","")}
    if kind in {"Impression","Audio"}:
        service = "Spooler" if kind == "Impression" else "Audiosrv"
        if any(s["service"] == service and s["etat"] == "stopped" for s in system.get("services",[])):
            return {"agent":"systeme","code":"service_arrete","cible":service}
    if kind == "Disque":
        requested = re.findall(r"\b([a-z]):", symptoms)
        volumes = system.get("volumes") or [{"volume":system.get("volume",""), "utilise_pct":system.get("disque",0)}]
        matching = [v for v in volumes if not requested or v["volume"][:1].casefold() in requested]
        full = [v for v in matching if v["utilise_pct"] >= settings["disque"]]
        if len(full) == 1 and full[0]["volume"]:
            return {"agent":"systeme","code":"seuil_disque","cible":full[0]["volume"]}
    if kind == "RAM" and system.get("ram",0) >= settings["ram"] and system.get("top_ram"):
        return {"agent":"systeme","code":"pression_memoire","cible":system["top_ram"][0]["nom"]}
    if kind == "Matériel":
        for device in system.get("peripheriques_en_erreur",[]):
            name = device.get("peripherique") or ""
            if name and any(w in symptoms for w in re.findall(r"\w{4,}",name.casefold())):
                return {"agent":"systeme","code":"peripherique_erreur","cible":name,"valeur":str(device.get("code"))}
    return None


def historical_plan(match, sig):
    result = match["resolution"]
    evidence = f"Nouvelle mesure concordante : {sig['code'].replace('_',' ')} · {sig['cible']}."
    return {"cause": "Un dossier présentant le même indice a été résolu. Hypothèse à reconfirmer : "
                     + (match.get("cause") or "cause non précisée lors de l’intervention précédente."),
            "objectif":"Vérifier si l’intervention documentée s’applique au dossier actuel.",
            "preuves":[evidence],"incertitude":"Des symptômes semblables peuvent avoir des causes différentes.",
            "etapes_technicien":["Comparer le symptôme actuel au dossier précédent.",
                                 "Examiner l’intervention déjà réussie : " + result["intervention"],
                                 "Vérifier le résultat actuel. Contrôle utilisé auparavant : " + result["controle"]],
            "message_utilisateur":"Le technicien dispose d’un cas semblable et de sa solution documentée.",
            "priorite":"normale","action":"EXAMEN","risque":"Confirmer la compatibilité des deux situations.",
            "preconditions":["Vérifier que la solution passée est adaptée à cette machine."],
            "verification":"Reproduire le symptôme initial et consigner le résultat du contrôle."}
