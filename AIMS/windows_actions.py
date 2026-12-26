"""Une seule opération sur un service Windows, vérifiée à nouveau lors de l’exécution."""
import ctypes
import os
import subprocess
import time
from ctypes import wintypes

import psutil

from network_checks import windows_path


def approved_services():
    import re
    return {name.strip().casefold() for name in os.getenv("AIMS_SERVICES_REPARABLES","Audiosrv").split(",")
            if re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,95}",name.strip())} | {"spooler"}


def can_start(name):
    if name.casefold() not in approved_services():
        return False
    if os.name != "nt":
        return False
    try:
        service = psutil.win_service_get(name)
        if service.status() != "stopped" or service.start_type() not in {"automatic", "manual"}:
            return False
        scm = ctypes.WinDLL("advapi32", use_last_error=True)
        scm.OpenSCManagerW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD)
        scm.OpenSCManagerW.restype = wintypes.HANDLE
        scm.OpenServiceW.argtypes = (wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD)
        scm.OpenServiceW.restype = wintypes.HANDLE
        scm.CloseServiceHandle.argtypes = (wintypes.HANDLE,)
        manager = scm.OpenSCManagerW(None, None, 0x0001)
        if not manager:
            return False
        try:
            handle = scm.OpenServiceW(manager, name, 0x0014)
            if not handle:
                return False
            scm.CloseServiceHandle(handle)
            return True
        finally:
            scm.CloseServiceHandle(manager)
    except (psutil.Error, OSError):
        return False


def start_service(name):
    if not can_start(name):
        raise ValueError("État, configuration ou droits du service modifiés. Intervention manuelle requise.")
    try:
        result = subprocess.run([windows_path("sc.exe"), "start", name], capture_output=True, timeout=6)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("La demande de démarrage a dépassé le délai. Contrôler son état.") from exc
    if result.returncode:
        raise ValueError(f"Windows a refusé le démarrage du service (code {result.returncode}).")
    end = time.monotonic() + 5
    while time.monotonic() < end:
        if psutil.win_service_get(name).status() == "running":
            break
        time.sleep(.25)
    return f"Démarrage de {name} demandé à Windows."


def spooler_can_start():
    return can_start("Spooler")


def start_spooler():
    return start_service("Spooler")
