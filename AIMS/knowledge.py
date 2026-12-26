"""Recherche locale dans les interventions terminées, avant la collecte d'un nouveau dossier."""
import json
import re
import unicodedata

import db

STOP = set("a ai alors au aux avec ce cet cette comme dans de decrit des du elle en est et il je la le les l mon ne pas par pour poste pc quand que qui se son sur un une apres lors depuis local persistante anomalie".split())
EQUIV = {"wifi": "wifi", "internet": "internet", "web": "internet", "connexion": "reseau",
         "connecte": "reseau", "reseau": "reseau", "navigateur": "navigateur", "memoire": "ram",
         "lenteur": "lent", "ralentit": "lent", "ralentissement": "lent", "fige": "blocage",
         "bloque": "blocage", "demarre": "demarrage", "crash": "plantage", "plante": "plantage"}


def tokens(text):
    norm = unicodedata.normalize("NFKD", text.casefold().replace("wi-fi", "wifi"))
    words = re.findall(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", norm.encode("ascii", "ignore").decode())
    return {EQUIV.get(w, w) for w in words if w not in STOP and len(w) > 1}


def resolution(row):
    data = row["data"]
    if data.get("resolution"):
        return data["resolution"]
    if row["status"] == "RESOLVED" and data.get("succes") is True:
        done = data.get("execution","")
        applied = isinstance(done,str) and done in {"Service témoin relancé","Processus témoin arrêté"}
        return {"mode": "automatique" if applied else "état rétabli observé", "resultat": "résolu",
                "intervention": done if isinstance(done,str) else "Action ancienne non qualifiée.",
                "controle": "Vérification enregistrée dans l’ancienne version."}
    return {}


def lookup(incident):
    words = tokens(incident["description"])
    hits = []
    # Ne compter que les succès documentés; les autres dossiers restent consultables en historique.
    candidates = db.run("""select id,kind,description,source,status,created,updated,data from incidents
                           where id<>:i and status='RESOLVED' order by coalesce(updated,created) desc""", i=incident["id"])
    for row in candidates:
        row["data"] = json.loads(row["data"])
        result = resolution(row)
        if result.get("resultat") != "résolu" or result.get("mode") == "état rétabli observé":
            continue
        old = tokens(row["description"])
        shared = words & old
        same_kind = (row["data"].get("profil") or row["kind"]) == (incident.get("profil") or incident["kind"])
        code_match = any(w.startswith("0x") or ("." in w and len(w) >= 5) for w in shared)
        same_monitor = incident["source"] == row["source"] == "MONITOR" and same_kind
        similarity = len(shared) / max(1, len(words | old))
        if not same_monitor and not (shared and (same_kind or code_match or similarity >= .65)):
            continue
        score = similarity + .22 * same_kind + .35 * code_match + .6 * same_monitor
        hits.append((score, {"id": row["id"], "categorie": row["kind"], "description": row["description"],
                             "date": row["updated"] or row["created"], "signature": row["data"].get("signature"),
                             "cause": result.get("cause_confirmee") or row["data"].get("plan", {}).get("cause", ""),
                             "mots": sorted(shared)[:12], "resolution": result,
                             "meme_categorie": same_kind}))
    return [hit for _, hit in sorted(hits, key=lambda pair: pair[0], reverse=True)[:5]]


def candidate_agents(hits):
    return {sig["agent"] for hit in hits if (sig := hit.get("signature")) and hit.get("meme_categorie")
            and sig.get("agent") in {"systeme", "reseau", "logs"}}
