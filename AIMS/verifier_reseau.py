"""Affiche le relevé réseau actuel utilisé par AIMS, en lecture seule et sans appel au LLM."""
import argparse
import os
import subprocess

from dotenv import load_dotenv
from pathlib import Path

from network_checks import allowed_sites, site_evidence


def main():
    load_dotenv(Path(__file__).with_name(".env"))
    sites=allowed_sites()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site",nargs="?",choices=sites,default=sites[0] if sites else None)
    site=parser.parse_args().site
    if not site:
        raise SystemExit("Renseignez au moins un domaine dans AIMS_DIAGNOSTIC_SITES.")
    evidence=site_evidence(site)
    hosts=evidence["hosts"]
    print("Fichier hosts pour",site,"·",hosts["etat"])
    if hosts["etat"]=="lu":
        print("  Adresses inscrites ·",", ".join(hosts["entrees"]) or "aucune entrée active")
    for k,label in (("cible","Site signalé"),("temoin","Site de comparaison")):
        if k in evidence:
            item=evidence[k]
            print(label,"·",item["site"])
            print("  Adresses obtenues ·",", ".join(item["adresses"]) or "aucune")
            print("  HTTPS ·",item.get("code") or item.get("etat","indisponible"))
    if os.name=="nt":
        from probes import IP_CONFIG, powershell
        try:
            ip=powershell(IP_CONFIG)
            print("Passerelle IPv4 du système ·",ip.get("passerelle") or "indisponible")
            for adapter in ip.get("interfaces",[]):
                dns=", ".join(str(v) for v in adapter.get("dns",[]) if v)
                print("  DNS configurés sur",adapter["interface"],"·",dns or "indisponibles")
        except (OSError,ValueError,subprocess.TimeoutExpired):
            print("Configuration IP des cartes Windows indisponible.")
    print("Pour valider le symptôme signalé, ouvrez aussi la page dans votre navigateur.")


if __name__=="__main__":
    main()
