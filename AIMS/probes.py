"""Collecteurs locaux, avec contrôles Windows spécialisés selon le symptôme."""
import ipaddress
import json
import os
import platform
import re
import socket
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psutil

from db import BASE, ROOT, now
from network_checks import local_service, site_evidence, windows_path

AGENTS = ("systeme", "logs", "reseau", "securite")
LOAD_LOCK = threading.Lock()

IP_CONFIG = r"""
$route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
    Sort-Object @{Expression={$_.RouteMetric + $_.InterfaceMetric}} | Select-Object -First 1
$adapters = @(Get-NetIPConfiguration -ErrorAction Stop | ForEach-Object {
    [pscustomobject]@{interface=$_.InterfaceAlias; index=$_.InterfaceIndex;
        etat=[string]$_.NetAdapter.Status; adresse=@($_.IPv4Address.IPAddress);
        passerelle=@($_.IPv4DefaultGateway.NextHop); dns=@($_.DNSServer.ServerAddresses)}
})
$proxy = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' -ErrorAction SilentlyContinue
[pscustomobject]@{interfaces=$adapters; passerelle=$route.NextHop;
    interface_defaut=$route.InterfaceIndex; proxy_manuel=[bool]$proxy.ProxyEnable;
    proxy_script=[bool]$proxy.AutoConfigURL} | ConvertTo-Json -Depth 6 -Compress
"""
DEVICES = r"""
@(Get-CimInstance Win32_PnPEntity -Filter 'ConfigManagerErrorCode <> 0' -ErrorAction Stop |
  Select-Object -First 12 | ForEach-Object {
    [pscustomobject]@{peripherique=$_.Name; classe=$_.PNPClass; code=$_.ConfigManagerErrorCode}
  }) | ConvertTo-Json -Depth 3 -Compress
"""
DEFENDER = r"""
$m = Get-MpComputerStatus -ErrorAction Stop
[pscustomobject]@{antivirus=$m.AntivirusEnabled; temps_reel=$m.RealTimeProtectionEnabled;
    signatures_jours=$m.AntivirusSignatureAge} | ConvertTo-Json -Compress
"""


def powershell(script, timeout=7):
    if os.name != "nt":
        raise OSError("Contrôle réservé à Windows")
    prefix = "$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);\n"
    proc = subprocess.run([windows_path(r"WindowsPowerShell\v1.0\powershell.exe"), "-NoProfile",
                           "-NonInteractive", "-Command", prefix + script],
                          capture_output=True, timeout=timeout)
    if proc.returncode:
        raise OSError("Source Windows inaccessible")
    out = proc.stdout.decode("utf-8-sig", errors="replace").strip()
    return json.loads(out) if out else []


def load_process():
    try:
        saved = json.loads((ROOT / "load.json").read_text())
        proc = psutil.Process(saved["pid"])
        if (proc.create_time() == saved["created"] and (BASE / "load_demo.py").as_posix().casefold()
                in [Path(arg).as_posix().casefold() for arg in proc.cmdline()[1:]]):
            return proc
    except (KeyError, ValueError, OSError, psutil.Error):
        pass
    return None


def launch_load():
    with LOAD_LOCK:
        if load_process() is None:
            proc = subprocess.Popen([sys.executable, str(BASE / "load_demo.py")])
            (ROOT / "load.json").write_text(json.dumps({"pid": proc.pid, "created": psutil.Process(proc.pid).create_time()}))


def metrics():
    disk = psutil.disk_usage(ROOT.anchor)
    return {"cpu": psutil.cpu_percent(.3), "ram": psutil.virtual_memory().percent, "disque": disk.percent}


def service_names(kind, description):
    names = {"Réseau": ["Dhcp", "Dnscache", "WlanSvc"], "Impression": ["Spooler"],
             "Audio": ["Audiosrv", "AudioEndpointBuilder"], "Mise à jour": ["wuauserv", "BITS"]}
    out = list(names.get(kind, []))
    for part, name in (("imprim", "Spooler"), ("audio", "Audiosrv"), ("mise à jour", "wuauserv")):
        if part in description.casefold() and name not in out:
            out.append(name)
    return out


DEVICE_CHECKS = {
    "Impression": r"""@(Get-CimInstance Win32_Printer -ErrorAction Stop | Select-Object -First 10 |
       ForEach-Object { [pscustomobject]@{imprimante=$_.Name; hors_connexion=$_.WorkOffline;
         par_defaut=$_.Default; etat=[string]$_.PrinterStatus} }) | ConvertTo-Json -Compress""",
    "Audio": r"""@(Get-CimInstance Win32_SoundDevice -ErrorAction Stop | Select-Object -First 8 |
       ForEach-Object { [pscustomobject]@{audio=$_.Name; etat=$_.Status; code=$_.ConfigManagerErrorCode} }) | ConvertTo-Json -Compress""",
    "Mise à jour": r"""[pscustomobject]@{
          redemarrage_CBS=(Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending');
          redemarrage_Update=(Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired')
        } | ConvertTo-Json -Compress""",
}


def local_volumes():
    result = []
    for part in psutil.disk_partitions():
        if any(word in part.opts.lower() for word in ("remote", "cdrom")) or not part.fstype:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
            result.append({"volume":part.mountpoint, "utilise_pct":usage.percent,
                           "libre_gio":round(usage.free / 2**30, 1), "format":part.fstype})
        except OSError:
            continue
        if len(result) >= 12:
            break
    return result


def system(kind, description):
    processes = list(psutil.process_iter(["pid", "name"], ad_value=None))
    for proc in processes:
        try:
            proc.cpu_percent()
        except psutil.Error:
            continue
    data = metrics()
    cores = psutil.cpu_count() or 1
    rows = []
    for proc in processes:
        if proc.pid == 0:
            continue
        try:
            cpu = proc.cpu_percent()
            rows.append({"nom": proc.info["name"] or "inconnu", "pid": proc.pid,
                         "cpu_machine": round(cpu / cores, 1), "cpu_coeurs": cpu,
                         "memoire_mio": round(proc.memory_info().rss / 2**20, 1)})
        except psutil.Error:
            continue
    demo = load_process()
    ram = psutil.virtual_memory()
    disk = psutil.disk_usage(ROOT.anchor)
    data.update(os=platform.platform(), coeurs=cores, ram_libre_mio=round(ram.available / 2**20),
                ram_totale_mio=round(ram.total / 2**20), volume=ROOT.anchor, disque_libre_gio=round(disk.free / 2**30, 1),
                uptime_heures=round((time.time() - psutil.boot_time()) / 3600, 1),
                demo_pid=demo.pid if demo else None, demo_creation=demo.create_time() if demo else None,
                demo_cpu=next((r["cpu_coeurs"] for r in rows if demo and r["pid"] == demo.pid), 0),
                top_cpu=sorted(rows, key=lambda r: -r["cpu_machine"])[:5],
                top_ram=sorted(rows, key=lambda r: -r["memoire_mio"])[:5])
    request = description.casefold()
    data["applications_signalees"] = [r for r in rows if len(r["nom"]) > 3 and
                                     r["nom"].casefold().removesuffix(".exe") in request][:12]
    if os.name == "nt":
        data["services"] = []
        for name in service_names(kind, description):
            try:
                status = psutil.win_service_get(name).status()
            except psutil.Error:
                status = "indisponible"
            data["services"].append({"service": name, "etat": status})
    if kind in ("Matériel", "Impression", "Audio", "Windows", "Mise à jour") or "pilote" in request:
        try:
            devices = powershell(DEVICES)
            data["peripheriques_en_erreur"] = devices if isinstance(devices, list) else [devices]
        except (OSError, subprocess.TimeoutExpired, ValueError):
            data["limites"] = ["État des périphériques indisponible."]
    if kind == "Disque":
        data["volumes"] = local_volumes()
    if kind == "Audio":
        from audio_windows import sample
        data["sortie_audio"] = sample()
        if data["sortie_audio"]["etat"] != "lu":
            data.setdefault("limites", []).append("État muet et volume de sortie indisponibles.")
    if kind in DEVICE_CHECKS:
        try:
            info = powershell(DEVICE_CHECKS[kind])
            data["materiel_cible"] = info if isinstance(info,list) else [info]
        except (OSError, ValueError, subprocess.TimeoutExpired):
            data.setdefault("limites", []).append("Contrôle spécialisé indisponible pour " + kind + ".")
    return data


def parse_events(raw):
    # wevtutil /uni:true renvoie de l'UTF-16. Aucun message brut, compte ou chemin n'est transmis.
    encoding = "utf-16" if raw.startswith((b"\xfe\xff", b"\xff\xfe")) else ("utf-16-le" if b"\x00" in raw[:100] else "utf-8-sig")
    xml = re.sub(r"<\?xml.*?\?>", "", raw.decode(encoding, errors="replace"))
    events = []
    for entry in ET.fromstring("<root>" + xml + "</root>").findall(".//{*}Event"):
        header = entry.find("{*}System")
        if header is None:
            continue
        provider = header.find("{*}Provider")
        stamp = header.find("{*}TimeCreated")
        record = {"id": header.findtext("{*}EventID", ""), "source": provider.get("Name", "") if provider is not None else "",
                  "date": stamp.get("SystemTime", "") if stamp is not None else "",
                  "niveau": header.findtext("{*}Level", "")}
        for field in entry.findall("{*}EventData/{*}Data"):
            name = field.get("Name", "")
            value = (field.text or "").strip()
            if name in {"AppName", "FaultingApplicationName", "ModuleName", "FaultingModuleName",
                        "ExceptionCode", "ErrorCode", "BugcheckCode"}:
                record[name] = value.replace("\\", "/").split("/")[-1][:100]
        events.append(record)
    return events


def journal(channel):
    if os.name != "nt":
        raise OSError("Journal disponible sur Windows")
    expression = "EventID=4625" if channel == "Security" else "(Level=1 or Level=2 or Level=3)"
    query = f"*[System[{expression} and TimeCreated[timediff(@SystemTime)<=3600000]]]"
    proc = subprocess.run([windows_path("wevtutil.exe"), "qe", channel, "/q:" + query,
                           "/c:20", "/rd:true", "/f:xml", "/uni:true"], capture_output=True, timeout=6)
    if proc.returncode:
        raise OSError("Lecture refusée ou journal indisponible")
    return parse_events(proc.stdout)


def logs(kind):
    channels = ["System", "Application"]
    if kind == "Réseau":
        channels.append("Microsoft-Windows-WLAN-AutoConfig/Operational")
    if kind == "Mise à jour":
        channels.append("Microsoft-Windows-WindowsUpdateClient/Operational")
    output = {}
    for name in channels:
        try:
            output[name] = {"etat": "lu", "evenements": journal(name)}
        except (OSError, subprocess.TimeoutExpired, ET.ParseError, ValueError) as exc:
            output[name] = {"etat": "indisponible", "motif": str(exc)[:120] if isinstance(exc, OSError) else type(exc).__name__}
    return output


def security(kind):
    data = {}
    try:
        data["evenements"] = journal("Security")
    except (OSError, subprocess.TimeoutExpired, ET.ParseError, ValueError):
        data["limites"] = ["Journal Security indisponible ou accès refusé."]
    if kind == "Sécurité":
        try:
            data["defender"] = powershell(DEFENDER)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            data.setdefault("limites", []).append("État Microsoft Defender indisponible.")
    return data


def network(service, kind, description):
    data = {"service_local": local_service(service)}
    data["interfaces"] = [{"nom": name, "active": status.isup, "debit_mbps": status.speed}
                          for name, status in psutil.net_if_stats().items()]
    if kind != "Réseau":
        return data
    data.update(site_evidence(description))
    try:
        config = powershell(IP_CONFIG)
        data["configuration_ip"] = config
        gateway = config.get("passerelle")
        if gateway and ipaddress.ip_address(gateway).version == 4:
            ping = subprocess.run([windows_path("ping.exe"), "-n", "1", "-w", "1200", gateway],
                                  capture_output=True, timeout=3)
            # Windows peut rendre 0 pour une réponse ICMP d'hôte inaccessible.
            data["passerelle_repond"] = ping.returncode == 0 and b"TTL=" in ping.stdout.upper()
    except (OSError, subprocess.TimeoutExpired, ValueError):
        data["limites"] = ["Configuration IP Windows ou mesure de la passerelle indisponible."]
    return data


def collect(service, kind, description, only=None):
    calls = {"systeme": lambda: system(kind, description), "logs": lambda: logs(kind),
             "reseau": lambda: network(service, kind, description), "securite": lambda: security(kind)}
    def measure(name, fn):
        try:
            values = fn()
            state = "OK"
            if name == "logs":
                successes = sum(item["etat"] == "lu" for item in values.values())
                state = "OK" if successes == len(values) else ("PARTIEL" if successes else "INDISPONIBLE")
            elif values.get("limites"):
                state = "PARTIEL" if len(values) > 1 else "INDISPONIBLE"
            return {"statut": state, "date": now(), "mesures": values}
        except Exception as exc:
            return {"statut": "INDISPONIBLE", "date": now(), "erreur": type(exc).__name__}
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {name: pool.submit(measure, name, fn) for name, fn in calls.items() if only is None or name in only}
        return {name: job.result() for name, job in jobs.items()}
