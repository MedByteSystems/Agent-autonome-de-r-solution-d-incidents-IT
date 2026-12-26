"""Contrôles réseau bornés. Seuls les domaines configurés peuvent être contactés."""
import ctypes
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

DOMAIN = re.compile(r"(?<![\w.@-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?![\w.-])", re.I)
TEST_SITE = "www.google.com"
TEST_RECORD = re.compile(rb"^[ \t]*(127\.0\.0\.1)[ \t]+www\.google\.com[ \t]+#[ \t]*AIMS_TEST[ \t]*$", re.I)
MAX_HOSTS_SIZE = 2 * 1024 * 1024


def allowed_sites():
    value = os.getenv("AIMS_DIAGNOSTIC_SITES", "www.google.com,www.microsoft.com")
    return tuple(dict.fromkeys(s for raw in value.split(",")
                               if DOMAIN.fullmatch(s := raw.strip().lower())))[:8]


def reported_sites(description):
    return [match.group().lower() for match in DOMAIN.finditer(description)
                 if not match.group().lower().endswith((".exe", ".dll", ".sys", ".msi", ".log"))]


def site_context(description):
    allowed = allowed_sites()
    mentioned = reported_sites(description)
    target = mentioned[0] if mentioned else (allowed[0] if allowed else "")
    return target, next((host for host in allowed if host != target), "")


def windows_path(name):
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / name)


def hosts_path():
    if os.name == "nt":
        return Path(windows_path("drivers/etc/hosts"))
    return Path("/etc/hosts")


def read_hosts(path, host):
    """Conserve uniquement les entrées actives du domaine examiné."""
    try:
        with path.open("rb") as file:
            raw = file.read(MAX_HOSTS_SIZE + 1)
        if len(raw) > MAX_HOSTS_SIZE:
            return {"etat": "fichier trop volumineux", "entrees": []}
        encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        entries = []
        for line in raw.decode(encoding, errors="replace").splitlines():
            fields = line.partition("#")[0].split()
            if len(fields) < 2 or host not in [s.lower().rstrip(".") for s in fields[1:]]:
                continue
            try:
                addr = str(ipaddress.ip_address(fields[0]))
            except ValueError:
                continue
            entries.append(addr)
        marker = host == TEST_SITE and len(entries) == 1 and any(TEST_RECORD.fullmatch(line) for line in raw.splitlines())
        return {"etat": "lu", "entrees": entries, "marque_demo": marker,
                "empreinte": hashlib.sha256(raw).hexdigest() if marker else ""}
    except OSError as exc:
        return {"etat": type(exc).__name__, "entrees": []}


def exclusive_hosts(path):
    """Ouvre le fichier Windows existant en exclusivité, sans suivre de point de réanalyse."""
    if os.name != "nt":
        raise PermissionError("Action disponible sur Windows.")
    from ctypes import wintypes
    import msvcrt
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    handle = create(str(path), 0xC0000000, 0, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
    except Exception:
        kernel.CloseHandle(wintypes.HANDLE(handle))
        raise
    stream = os.fdopen(fd, "r+b")
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        stream.close()
        raise PermissionError("Type de fichier non autorisé.")
    return stream


def comment_test_entry(stream, digest):
    """Change un seul octet de la ligne témoin en commentaire, sous verrou exclusif."""
    raw = stream.read(MAX_HOSTS_SIZE + 1)
    if len(raw) > MAX_HOSTS_SIZE or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Le fichier a changé depuis le diagnostic. Relancer l’analyse.")
    offsets = []
    offset = 0
    for line in raw.splitlines(keepends=True):
        match = TEST_RECORD.fullmatch(line.rstrip(b"\r\n"))
        if match:
            offsets.append(offset + match.start(1))
        offset += len(line)
    if len(offsets) != 1:
        raise ValueError("Ligne de test absente ou ambiguë.")
    stream.seek(offsets[0])
    stream.write(b"#")
    stream.flush()
    os.fsync(stream.fileno())


def can_comment_test():
    try:
        with exclusive_hosts(hosts_path()):
            return True
    except OSError:
        return False


def restore_test_site(digest):
    with exclusive_hosts(hosts_path()) as file:
        comment_test_entry(file, digest)
    try:
        result = subprocess.run([windows_path("ipconfig.exe"), "/flushdns"],
                                capture_output=True, timeout=5, check=False)
        flushed = result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        flushed = False
    return "Ligne AIMS_TEST neutralisée. " + ("Cache DNS vidé." if flushed else "Purge du cache non confirmée.")


def resolve(host):
    # La résolution système peut dépasser le délai d'une socket. Le sous-processus est borné.
    command = ("import json,socket,sys; print(json.dumps(sorted(set(a[4][0] for a in "
               "socket.getaddrinfo(sys.argv[1],443,type=socket.SOCK_STREAM)))))")
    try:
        proc = subprocess.run([sys.executable, "-I", "-c", command, host],
                              capture_output=True, text=True, timeout=4, check=False)
        if proc.returncode:
            return [], "La résolution système a échoué."
        return json.loads(proc.stdout)[:12], ""
    except subprocess.TimeoutExpired:
        return [], "Résolution hors délai."
    except (OSError, ValueError):
        return [], "Résolution indisponible."


def probe_site(host):
    if host not in allowed_sites():
        return {"site": host, "etat": "hors périmètre", "adresses": [], "tcp": None, "https": None,
                "detail": "Ce domaine ne figure pas dans AIMS_DIAGNOSTIC_SITES."}
    addresses, error = resolve(host)
    row = {"site": host, "adresses": addresses, "tcp": None, "https": None, "detail": error}
    if not addresses:
        row["etat"] = "résolution impossible"
        return row
    public = [ip for ip in addresses if ipaddress.ip_address(ip).is_global
              and not ipaddress.ip_address(ip).is_multicast]
    if len(public) != len(addresses):
        row.update(etat="adresse locale ou réservée",
                   detail="La résolution aboutit à une adresse non publique. Son périmètre interdit la connexion externe.")
        return row
    # Connexion à l'adresse déjà vérifiée. Le certificat TLS reste validé pour le domaine.
    start = time.monotonic()
    row.update(tcp=False, https=False)
    deadline = start + 5
    for address in sorted(public, key=lambda value: ":" in value)[:3]:
        remaining = deadline - time.monotonic()
        if remaining < 0.1:
            break
        try:
            with socket.create_connection((address, 443), timeout=min(remaining, 2.5)) as tcp:
                row["tcp"] = True
                with ssl.create_default_context().wrap_socket(tcp, server_hostname=host) as tls:
                    tls.settimeout(max(0.2, deadline - time.monotonic()))
                    path = "/generate_204" if host == TEST_SITE else "/"
                    tls.sendall(f"HEAD {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode("ascii"))
                    response = http.client.HTTPResponse(tls)
                    response.begin()
                    row.update(etat="réponse HTTP reçue", https=True, code=response.status,
                               ms=round((time.monotonic() - start) * 1000), detail="")
                    response.close()
                    return row
        except (OSError, http.client.HTTPException) as exc:
            row["detail"] = type(exc).__name__
    row["etat"] = "échec HTTPS" if row["tcp"] else "échec TCP 443"
    return row


def local_service(service):
    start = time.monotonic()
    try:
        response = httpx.get(f"http://127.0.0.1:{service.port}/health", timeout=3, trust_env=False)
        ok = response.status_code == 200 and response.json().get("instance") == service.token
        return {"accessible": ok, "ms": round(1000 * (time.monotonic() - start)), "code": response.status_code}
    except (OSError, httpx.HTTPError, ValueError):
        return {"accessible": False}


def site_evidence(description):
    target, control = site_context(description)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {role: pool.submit(probe_site, host) for role, host in
                (("cible", target), ("temoin", control)) if host}
        hosts = read_hosts(hosts_path(), target) if target else {"etat": "aucun domaine", "entrees": []}
        result = {role: job.result() for role, job in jobs.items()}
    result["hosts"] = hosts
    return result
