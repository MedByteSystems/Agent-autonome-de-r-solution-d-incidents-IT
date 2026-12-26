"""Lit ou réactive le son de la sortie Windows par défaut de la session AIMS."""
import os
from contextlib import contextmanager

@contextmanager
def output():
    if os.name != "nt":
        raise OSError("Mesure disponible sur Windows.")
    import comtypes
    from pycaw.pycaw import AudioUtilities
    comtypes.CoInitialize()
    try:
        device = AudioUtilities.GetSpeakers()
        if device is None:
            raise OSError("Aucune sortie audio par défaut.")
        yield device, device.EndpointVolume
    finally:
        comtypes.CoUninitialize()

def sample():
    try:
        with output() as (device, level):
            return {"etat":"lu","sortie":device.FriendlyName,"identifiant":device.id,
                    "muet":bool(level.GetMute()), "volume_pct":round(level.GetMasterVolumeLevelScalar()*100,1)}
    except Exception as exc:
        return {"etat":"indisponible","motif":type(exc).__name__}

def unmute(target):
    try:
        with output() as (device, level):
            if device.id != target or not level.GetMute():
                raise ValueError("La sortie ou son état a changé depuis la décision.")
            level.SetMute(0,None)
    except ValueError:
        raise
    except Exception as exc:
        raise RuntimeError("Windows n’a pas confirmé la commande audio.") from exc
    return "Mode muet désactivé sur la sortie approuvée. Volume conservé."
