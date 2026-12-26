"""Sépare mesures, règles explicites, suggestions du modèle et actions exécutables."""
import ipaddress
import re
from typing import Literal
from pydantic import BaseModel, Field

from network_checks import TEST_SITE, can_comment_test, reported_sites
from windows_actions import spooler_can_start, can_start, approved_services

class Plan(BaseModel):
    cause: str
    incertitude: str
    objectif: str
    preuves: list[str]
    etapes_technicien: list[str] = Field(min_length=1)
    message_utilisateur: str
    priorite: Literal["faible", "normale", "élevée", "critique"]
    action: Literal["STOP_DEMO", "RESTART_DEMO", "EXAMEN", "RESTORE_TEST_HOST", "START_SPOOLER","UNMUTE_OUTPUT","START_APPROVED_SERVICE"]
    risque: str
    preconditions: list[str]
    verification: str


ACTION_NAMES = {"START_APPROVED_SERVICE":"Démarrer le service Windows identifié","UNMUTE_OUTPUT":"Désactiver le mode muet de la sortie Windows","START_SPOOLER":"Démarrer le spouleur d’impression Windows", "EXAMEN": "Intervention humaine", "STOP_DEMO": "Arrêter la charge témoin AIMS",
                "RESTART_DEMO": "Relancer le service HTTP témoin AIMS",
                "RESTORE_TEST_HOST": "Neutraliser la ligne AIMS_TEST de www.google.com et actualiser le cache DNS"}

def scrub(value):
    value = re.sub(r"(?i)\b(authorization|bearer|password|mot de passe|mdp|api[ _-]?key|clé[ _-]?api|token|secret)\b[\s:=\"']+\S+",
                   "[secret masqué]", value)
    value = re.sub(r"(?i)\b(?:AIza[\w-]{20,}|AQ\.[\w-]{18,}|gsk_[\w-]{12,}|sk-[\w-]{15,}|eyJ[\w-]+\.[\w-]+\.[\w-]+)", "[clé masquée]", value)
    value = re.sub(r"(?i)[\w.+-]+@[\w.-]+\.[a-z]{2,}", "[courriel masqué]", value)
    value = re.sub(r"(?i)([a-z]:\\users\\)[^\\\s]+", r"\1[compte]", value)
    return value[:1600]


def clean_for_model(value):
    if isinstance(value, dict):
        return {k: clean_for_model(v) for k, v in value.items()
                if k not in {"empreinte", "demo_pid", "demo_creation", "pid", "index", "acteur"}}
    if isinstance(value, list):
        return [clean_for_model(v) for v in value[:20]]
    return scrub(value) if isinstance(value, str) else value


def values(agents, key):
    return agents.get(key, {}).get("mesures", {})


def classify(incident, agents, settings):
    kind = incident["kind"]
    sys = values(agents, "systeme")
    net = values(agents, "reseau")
    site = net.get("cible", {})
    entries = set(net.get("hosts", {}).get("entrees", []))
    addresses = set(site.get("adresses", []))
    if kind == "Réseau" and addresses and addresses <= entries and all(ipaddress.ip_address(ip).is_loopback for ip in addresses):
        code = "hosts_loopback" if site["site"] in reported_sites(incident["description"]) else "hosts_temoin"
        return {"agent": "reseau", "code": code, "cible": site["site"], "valeur": ",".join(sorted(addresses))}
    if kind == "Réseau" and addresses and all(ipaddress.ip_address(ip).is_loopback for ip in addresses):
        return {"agent": "reseau", "code":"boucle_non_attribuee", "cible":site["site"], "valeur":",".join(sorted(addresses))}
    audio = sys.get("sortie_audio", {})
    if kind == "Audio" and audio.get("etat") == "lu" and audio.get("muet") is True and audio.get("identifiant"):
        return {"agent":"systeme","code":"sortie_muette","cible":audio["identifiant"]}
    if kind == "Impression" and any(v["service"] == "Spooler" and v["etat"] == "stopped" for v in sys.get("services", [])):
        return {"agent":"systeme", "code":"spouleur_arrete","cible":"Spooler"}
    svc=sys.get("service_interroge",{})
    if svc.get("etat")=="stopped" and svc.get("service","").casefold() in approved_services():
        return {"agent":"systeme","code":"service_autorise_arrete","cible":svc["service"]}
    if kind == "Service" and net.get("service_local", {}).get("accessible") is False:
        if incident["source"] == "MONITOR" or re.search(r"\b(aims|témoin|temoin|démo|demo)\b", incident["description"], re.I):
            return {"agent": "reseau", "code": "service_aims", "cible": "service HTTP témoin"}
    if kind == "CPU" and sys.get("demo_pid") and sys.get("demo_cpu", 0) >= 20 and (
            incident["source"] == "MONITOR" or re.search(r"\b(aims|témoin|temoin|démo|demo)\b", incident["description"], re.I)):
        return {"agent": "systeme", "code": "charge_aims", "cible": "charge témoin"}
    # La pression mémoire seule ne permet pas de réutiliser la correction apportée à un autre incident.
    return None


def auto_option(signature, agents):
    if not signature:
        return {"action": "EXAMEN", "motif": "Ce cas nécessite une intervention manuelle."}
    code = signature["code"]
    if code == "service_autorise_arrete" and can_start(signature["cible"]):
        return {"action":"START_APPROVED_SERVICE","cible":signature["cible"],"motif":"Service arrêté autorisé par la configuration locale : "+signature["cible"]}
    if code == "sortie_muette":
        return {"action":"UNMUTE_OUTPUT","cible":signature["cible"],"motif":"Réactiver le son de la sortie mesurée sans changer son volume."}
    if code == "hosts_loopback":
        hosts = values(agents, "reseau").get("hosts", {})
        if signature["cible"] == TEST_SITE and hosts.get("marque_demo") and can_comment_test():
            return {"action":"RESTORE_TEST_HOST", "cible":TEST_SITE, "empreinte":hosts["empreinte"],
                    "motif":"Seule la ligne de test identifiée sera commentée. Les autres entrées sont conservées."}
        return {"action":"EXAMEN", "motif":"Modification manuelle requise : entrée non marquée AIMS_TEST ou fichier protégé en écriture."}
    if code == "spouleur_arrete" and spooler_can_start():
        return {"action":"START_SPOOLER","motif":"Windows autorise le démarrage du spouleur arrêté. Les travaux en attente peuvent repartir. Une impression réelle devra être confirmée."}
    if code == "charge_aims":
        sys = values(agents, "systeme")
        return {"action":"STOP_DEMO", "pid":sys["demo_pid"], "creation":sys["demo_creation"],
                "motif":"Processus créé par AIMS et identifié par son PID et son heure de création."}
    if code == "service_aims":
        return {"action":"RESTART_DEMO", "motif":"Le point de contrôle du service témoin ne répond plus."}
    return {"action":"EXAMEN", "motif":"Examen nécessaire."}


def facts(incident, agents, settings, memory):
    # Les sources non lues sont signalées explicitement.
    return clean_for_model({"categorie": incident["kind"], "description": incident["description"],
                            "profil": incident.get("profil", incident["kind"]),
                            "seuils": settings, "observations": agents,
                            "precedents": [{"symptomes": m["description"], "cause_probable": m["cause"],
                                            "cause_constatee_par_le_technicien": m["resolution"].get("cause_confirmee"),
                                            "intervention": m["resolution"].get("intervention"),
                                            "controle": m["resolution"].get("controle")} for m in memory]})


def confirmed_plan(sig, agents):
    net = values(agents, "reseau")
    sys = values(agents, "systeme")
    if sig["code"]=="service_autorise_arrete":
        name=sig["cible"]
        return dict(cause=f"Le service Windows {name} examiné est arrêté.",preuves=[f"État lu sur Windows : {name} · stopped."],
                    objectif="Vérifier si ce service intervient dans la fonction signalée.",incertitude="Un arrêt peut être volontaire ou normal.",
                    etapes_technicien=["Confirmer le rôle du service et que son démarrage est souhaité.","Autoriser son démarrage si pertinent.","Retester le geste initial."],
                    preconditions=["Confirmer la cible et vérifier les conséquences du démarrage."],risque="Le service peut reprendre ses opérations en attente.",
                    verification="Service démarré puis symptôme contrôlé avec l’utilisateur.",message_utilisateur=f"Le technicien vérifie le service {name}.",
                    priorite="normale",action="EXAMEN")
    if sig["code"] == "sortie_muette":
        info = sys["sortie_audio"]
        return dict(cause="La sortie audio par défaut de Windows est en mode muet.",
                    preuves=[f"Sortie : {info['sortie']}. Mode muet actif. Volume réglé à {info['volume_pct']} %."],
                    objectif="Rétablir le son de la sortie utilisée.",incertitude="Le volume propre à l’application et la sortie physique restent à vérifier.",
                    etapes_technicien=["Confirmer la sortie utilisée et le volume souhaité.","Désactiver le mode muet.","Lire un son et demander s’il est audible."],
                    preconditions=["Prévenir l’utilisateur avant la reprise du son."],risque="Un son en cours peut devenir audible immédiatement.",
                    verification="Mode muet désactivé sur la même sortie puis son entendu.",message_utilisateur="La sortie Windows est en mode muet.",
                    priorite="normale",action="UNMUTE_OUTPUT")
    if sig["code"] in {"hosts_loopback","hosts_temoin"}:
        target, ip = sig["cible"], sig["valeur"]
        obs = [f"Le résolveur système renvoie {ip} pour {target}.",
               f"Une entrée active du fichier hosts associe ce nom à {ip}."]
        ctrl = net.get("temoin", {})
        if ctrl.get("https"):
            obs.append(f"Le site témoin {ctrl['site']} répond en HTTPS (HTTP {ctrl['code']}).")
        else:
            obs.append("L’accès général à Internet reste à confirmer séparément.")
        if sig["code"] == "hosts_temoin":
            return dict(cause=f"Le test par défaut sur {target} rencontre une règle hosts locale. Il faut identifier le site en échec pour l’utilisateur.",
                        preuves=obs, objectif="Déterminer si la plainte concerne ce domaine ou une panne plus large.",
                        incertitude="Le signalement ne précise pas ce nom de domaine.",
                        etapes_technicien=["Demander l’adresse exacte et le message du navigateur.",
                                           "Comparer cette adresse au résultat du site de contrôle et compléter le dossier."],
                        preconditions=[], risque="La règle du domaine de test peut être volontaire.",
                        verification="Reproduire l’erreur sur l’adresse réellement signalée.",
                        message_utilisateur="Précisez le site et le message affiché pour cibler le contrôle.",
                        priorite="normale",action="EXAMEN")
        return dict(cause=f"Une entrée locale du fichier hosts redirige {target} vers la boucle locale ({ip}).",
                    preuves=obs, objectif=f"Rétablir l’accès à {target}.",
                    incertitude="L’origine et le caractère intentionnel de cette règle sont à confirmer avec le technicien.",
                    etapes_technicien=[f"Confirmer que la redirection de {target} n’est plus souhaitée.",
                        "Sauvegarder le fichier hosts, puis neutraliser uniquement la ligne identifiée après autorisation.",
                        "Actualiser le cache du résolveur si nécessaire. Retester le nom et la page signalée."],
                    preconditions=["Vérifier les droits d’écriture et la finalité de la règle avant de la modifier."],
                    risque="Une règle volontaire peut faire partie d’une politique locale.",
                    verification=f"Vérifier que {target} retrouve une adresse publique et répond en HTTPS, puis rouvrir la page.",
                    message_utilisateur=f"Une règle sur ce PC redirige {target} vers le PC lui-même.",
                    priorite="normale", action="EXAMEN")
    if sig["code"] == "boucle_non_attribuee":
        return dict(cause=f"Le site {sig['cible']} renvoie vers ce PC ({sig['valeur']}). L’origine de cette réponse reste à établir.",
                    preuves=["Résolution système vers la boucle locale.", "Aucune entrée hosts concordante confirmée pour ce nom."],
                    objectif="Identifier la source de la redirection locale.", incertitude="Cette adresse du site ne renseigne pas l’adresse du serveur DNS.",
                    etapes_technicien=["Vérifier si le fichier hosts a pu être lu et comparer le nom exact.",
                        "Consulter les serveurs DNS configurés, le cache local et les politiques de filtrage.",
                        "Comparer le domaine signalé et le site témoin avant de modifier des paramètres."],
                    preconditions=[], risque="Un filtrage local volontaire peut être en place.",
                    verification="Retester le nom puis la page signalée après avoir identifié la cause.",
                    message_utilisateur="Le nom du site renvoie vers ce PC. Le technicien recherche la source.",
                    priorite="normale", action="EXAMEN")
    if sig["code"] == "spouleur_arrete":
        return dict(cause="Le spouleur d’impression Windows est arrêté sur ce PC.",
                    preuves=["Le service Windows Spooler est à l’arrêt."], objectif="Permettre la prise en charge des impressions.",
                    incertitude="L’état du service explique un obstacle local. La sortie papier reste à contrôler.",
                    etapes_technicien=["Confirmer que le service doit fonctionner et que les impressions en attente peuvent repartir.",
                                       "Démarrer le spouleur avec l’autorisation du technicien.",
                                       "Imprimer une page de test et confirmer sa réception sur l’imprimante concernée."],
                    preconditions=["Vérifier que l’arrêt du spouleur n’est pas une décision d’administration."],
                    risque="Des travaux en attente peuvent être imprimés immédiatement.",
                    verification="État du spouleur en cours d’exécution, puis page reçue ou impression confirmée par l’utilisateur.",
                    message_utilisateur="Le service qui transmet les documents à l’imprimante est arrêté.", priorite="normale", action="EXAMEN")
    if sig["code"] == "service_aims":
        return dict(cause="Le service HTTP témoin de ce PC ne répond pas à son contrôle de santé.",
                    preuves=["Échec du contrôle de santé du service AIMS."], objectif="Rétablir le service local.",
                    incertitude="La mesure confirme l’indisponibilité. L’origine de l’arrêt reste à établir.",
                    etapes_technicien=["Consulter le journal du service AIMS.", "Relancer le service si son arrêt est involontaire.",
                                       "Contrôler la réponse et l’identité de l’instance."],
                    preconditions=["Confirmer que le service peut être remis en service."], risque="Brève interruption locale.",
                    verification="Obtenir HTTP 200 avec l’identifiant attendu de l’instance AIMS.",
                    message_utilisateur="Le service local AIMS est indisponible.", priorite="normale", action="RESTART_DEMO")
    return dict(cause="La charge témoin AIMS utilise du temps processeur pendant le signalement.",
                preuves=[f"Charge témoin : {sys.get('demo_cpu')} % d’un cœur.", f"CPU total : {sys.get('cpu')} %."],
                objectif="Supprimer la charge témoin puis mesurer le symptôme.", incertitude="D’autres processus peuvent aussi contribuer à la charge.",
                etapes_technicien=["Confirmer l’identité du processus témoin.", "Arrêter cette charge puis comparer le CPU."],
                preconditions=["Valider que le test CPU est terminé."], risque="Arrêt du calcul de démonstration.",
                verification="Confirmer l’arrêt du processus ciblé et une baisse du CPU total.",
                message_utilisateur="AIMS a identifié sa charge CPU de test.", priorite="normale", action="STOP_DEMO")


def complementary_checks(sig, agents):
    if sig["code"] == "spouleur_arrete":
        return {"file":"Ouvrir la file de l’imprimante signalée et repérer le document en attente.",
                "imprimante":"Vérifier quelle imprimante est sélectionnée dans l’application."}
    if sig["code"] in {"hosts_loopback","boucle_non_attribuee"}:
        net = values(agents,"reseau")
        options = {"portee":"Demander si un autre appareil sur le même Wi-Fi arrive à ouvrir ce domaine.",
                   "navigateur":"Comparer la page ouverte dans le navigateur au test HTTPS direct de l’agent."}
        config = net.get("configuration_ip",{})
        if config.get("proxy_manuel") or config.get("proxy_script"):
            options["proxy"] = "Comparer la configuration proxy de la session au test direct de l’agent."
        return options
    return {}


def fallback_plan(incident, agents):
    sys = values(agents, "systeme")
    values_found = [f"{key} mesuré à {sys[key]} %." for key in ("cpu","ram","disque") if key in sys]
    cause = "Cause indéterminée avec les sources disponibles."
    steps = ["Reproduire le symptôme avec l’utilisateur et noter le message exact et son heure.",
             "Comparer les relevés ci-dessous à l’heure du problème.",
             "Documenter l’intervention et retester l’opération initiale."]
    if incident["kind"] == "Audio":
        info = sys.get("sortie_audio",{})
        values_found = ([f"Sortie : {info['sortie']}. Mode muet : {info['muet']}. Volume : {info['volume_pct']} %."] if info.get("etat") == "lu"
                        else ["État muet et volume de la sortie Windows indisponibles."])
        steps = ["Vérifier la sortie choisie et son volume dans Windows.","Contrôler le mélangeur de volume de l’application.","Lire un son et vérifier avec l’utilisateur."]
    if incident["kind"] == "Réseau":
        site = values(agents, "reseau").get("cible", {})
        values_found.append(f"Contrôle de {site.get('site', 'la cible')} : {site.get('etat', 'indisponible')}.")
        steps = ["Comparer la résolution du site au fichier hosts et aux DNS configurés de l’interface.",
                 "Comparer le test HTTPS de la cible à celui du site témoin.",
                 "Retester la page signalée puis consigner le résultat."]
    return dict(cause=cause, preuves=values_found, objectif="Isoler le symptôme signalé.",
                incertitude="Le modèle distant n’a pas fourni de diagnostic exploitable.",
                etapes_technicien=steps, preconditions=[], risque="Vérifier la cause avant toute modification.",
                verification="Reproduire le geste initial et noter le résultat observable.",
                message_utilisateur="Les relevés sont disponibles pour le technicien.", priorite="normale", action="EXAMEN")
