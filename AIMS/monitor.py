"""Ouvre des dossiers après plusieurs échantillons effectivement observés."""
import json
import os
import time

import httpx
import psutil

import db
import probes
from network_checks import allowed_sites, probe_site


def health_ok():
    try:
        endpoint = json.loads((db.ROOT / "service_endpoint.json").read_text())
        response = httpx.get(f"http://127.0.0.1:{int(endpoint['port'])}/health",
                             timeout=2, trust_env=False)
        return response.status_code == 200 and response.json().get("instance") == endpoint["instance"]
    except (OSError, ValueError, KeyError, httpx.HTTPError):
        return False


def spooler_stopped():
    if os.name == "nt":
        try:
            return psutil.win_service_get("Spooler").status() == "stopped"
        except psutil.Error:
            pass
    return None


class Monitoring:
    def __init__(self):
        self.counts = {}
        self.emitted = set()
        self.next_site = 0
        self.last_config = None

    def sample(self, key, kind, anomaly, description, required):
        if anomaly is not True:
            self.counts[key] = 0
            if anomaly is False:
                self.emitted.discard(key)
            return
        self.counts[key] = self.counts.get(key,0) + 1
        if self.counts[key] >= required and key not in self.emitted:
            db.create("monitor",kind,description + f" Anomalie constatée pendant {self.counts[key]} contrôles.",
                      "MONITOR",capteur=key)
            self.emitted.add(key)

    def tick(self, cfg):
        if cfg != self.last_config:
            self.counts.clear()
            self.emitted.clear()
            self.next_site = 0
            self.last_config = cfg.copy()
        if not cfg["actif"]:
            return
        required = cfg["consecutives"]
        current = probes.metrics()
        for key,kind in (("cpu","CPU"),("ram","RAM"),("disque","Disque")):
            self.sample(kind,kind,current[key]>=cfg[key],
                        f"{kind} : {current[key]:g} % pour un seuil de {cfg[key]} %.",required)
        self.sample("Service","Service",not health_ok(),"Le service témoin AIMS ne répond plus au contrôle de santé.",required)
        if cfg["surveiller_spouleur"]:
            self.sample("Spooler","Impression",spooler_stopped(),"Le spouleur d’impression Windows est arrêté.",required)
        host = cfg["site_suivi"]
        if host and host in allowed_sites() and time.monotonic() >= self.next_site:
            result = probe_site(host)
            code = result.get("code") or 0
            failed = result.get("etat") in {"résolution impossible","adresse locale ou réservée","échec HTTPS","échec TCP 443"} or code >= 500
            self.sample("https:"+host,"Réseau",failed,f"Le contrôle HTTPS de {host} signale : {result.get('etat','indéterminé')}"
                        + (f" (HTTP {code})." if code else "."),required)
            self.next_site = time.monotonic() + cfg["intervalle_site"]


def main():
    db.init()
    monitor = Monitoring()
    while True:
        cfg = db.settings()
        db.run("insert or replace into meta values('monitor_time',:t)",t=db.now())
        monitor.tick(cfg)
        time.sleep(cfg["intervalle"])


if __name__ == "__main__":
    main()
