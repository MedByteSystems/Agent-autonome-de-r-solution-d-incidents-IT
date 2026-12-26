"""Évaluation isolée de la signature locale ARI. Aucun appel au LLM ou à Windows."""
import csv
import sys
from pathlib import Path

from evidence_match import fingerprint


def mesures(ag, **valeurs):
    return {ag: {"mesures": valeurs}}


def impression(etat):
    return mesures("systeme", services=[{"service": "Spooler", "etat": etat}])


def audio(muet):
    return mesures("systeme", sortie_audio={"etat": "lu", "identifiant": "sortie-test", "muet": muet})


def site(adresses, entrees):
    return mesures("reseau", cible={"site": "www.google.com", "adresses": adresses},
                   hosts={"entrees": entrees})


def disque():
    return mesures("systeme", volumes=[{"volume": "C:", "utilise_pct": 60},
                                     {"volume": "D:", "utilise_pct": 96}])


boucle = ["127.0.0.1"]
cas = [
    ("Impression", "Impression impossible", impression("stopped"), "spouleur_arrete"),
    ("Impression", "Impression impossible", impression("running"), None),
    ("Impression", "Impression impossible", {"systeme": {"statut": "INDISPONIBLE"}}, None),
    ("Audio", "Plus de son", audio(True), "sortie_muette"),
    ("Audio", "Plus de son", audio(False), None),
    ("Réseau", "www.google.com inaccessible", site(boucle, boucle), "hosts_loopback"),
    ("Réseau", "www.google.com inaccessible", site(boucle, []), "boucle_non_attribuee"),
    ("Réseau", "www.google.com inaccessible", site(["0.0.0.0"], ["0.0.0.0"]), "hosts_blocage"),
    ("Disque", "Le disque D: est plein", disque(), "seuil_disque"),
    ("Disque", "Le disque C: est plein", disque(), None),
]


def main():
    writer = csv.writer(sys.stdout, delimiter=";")
    writer.writerow(["Cas", "Catégorie", "Attendu", "Obtenu", "Concordance"])
    for n, (categorie, texte, agents, attendu) in enumerate(cas, 1):
        dossier = {"kind": categorie, "description": texte}
        signature = fingerprint(dossier, agents, {"disque": 95, "ram": 90})
        observe = signature["code"] if signature else None
        writer.writerow([n, categorie, attendu or "abstention", observe or "abstention",
                         "oui" if attendu == observe else "non"])


if __name__ == "__main__":
    main()
