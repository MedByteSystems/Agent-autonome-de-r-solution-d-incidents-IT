"""Présentation du dossier courant et des mesures, y compris celles des versions précédentes."""
import re
from datetime import datetime

import streamlit as st
import ari_design as design

STATUS = {"NEW":"Créé", "QUEUED":"En file", "DIAGNOSING":"Diagnostic en cours", "PLANNING":"Préparation du plan",
          "WAITING_APPROVAL":"Décision du technicien", "EXECUTING":"Correction en cours", "VERIFYING":"Vérification",
          "MANUAL_IN_PROGRESS":"Intervention manuelle en cours", "RESOLVED":"Résolu", "ESCALATED":"À prendre en charge",
          "FAILED":"Échec technique", "REFUSED":"Intervention refusée", "UNRESOLVED":"Non résolu"}
AGENTS = {"systeme":"Système", "reseau":"Réseau", "logs":"Journaux Windows", "securite":"Sécurité"}
STATES = {"OK":"Collecte réussie","PARTIEL":"Collecte partielle","INDISPONIBLE":"Source indisponible"}
LABELS = {
    "cpu":"CPU machine (%)","ram":"Mémoire utilisée (%)","disque":"Espace disque utilisé (%)","demo_cpu":"CPU de la charge témoin (% d’un cœur)",
    "cpu_machine":"CPU machine (%)","cpu_coeurs":"CPU cumulé (% d’un cœur)","memoire_mio":"Mémoire résidente (Mio)",
    "ram_libre_mio":"RAM disponible (Mio)","ram_totale_mio":"RAM installée (Mio)","disque_libre_gio":"Espace libre (Gio)",
    "uptime_heures":"Depuis le démarrage (h)","coeurs":"Processeurs logiques","os":"Système d’exploitation",
    "service_local":"Service HTTP AIMS","configuration_ip":"Configuration réseau de Windows","cible":"Site étudié",
    "temoin":"Site de comparaison","hosts":"Fichier hosts pour ce nom","marque_demo":"Ligne de test AIMS reconnue",
    "entrees":"Adresses inscrites","adresses":"Adresses obtenues pour le site","dns":"Serveurs DNS",
    "tcp":"Connexion TCP","https":"Réponse HTTPS","ms":"Durée (ms)","code":"Code","dns_resolution":"Adresse obtenue pour le site",
    "ancienne_resolution":"Résolution locale (ancien relevé)","code_http":"Code HTTP","local_service_accessible":"Service AIMS joignable","local_service_latency_ms":"Durée rapportée (ms)",
    "local_dns":"Résolution de localhost","default_gateway":"Passerelle","internet_tcp_443":"TCP vers le site",
    "internet_http":"HTTPS vers le site","http_status":"Code HTTP","internet_latency_ms":"Durée du contrôle externe (ms)",
    "gateway_reachable":"Réponse ICMP","top":"Processus actifs (ancien relevé)","top_cpu":"Processus les plus actifs",
    "top_ram":"Processus utilisant le plus de RAM","applications_signalees":"Processus correspondant au signalement",
    "peripheriques_en_erreur":"Périphériques signalés en erreur","materiel_cible":"Contrôles spécialisés",
    "evenements":"Événements correspondants","proxy_manuel":"Proxy manuel de la session","proxy_script":"Script proxy configuré",
    "partiel":"Partiel","date":"Heure du relevé","nom":"Nom","pid":"PID","actif":"Actif","passerelle_repond":"Réponse ICMP de la passerelle",
    "interface_defaut":"Index de l’interface par défaut","debit_mbps":"Débit de liaison (Mbit/s)","os_version":"Version de Windows",
    "demo_pid":"PID de la charge témoin","libre_gio":"Libre (Gio)","utilise_pct":"Utilisé (%)",
}
HIDDEN = {"empreinte","demo_creation","ticket","thread_id","instance"}
ACTIONS = {"START_APPROVED_SERVICE":"Démarrer le service Windows identifié","UNMUTE_OUTPUT":"Désactiver le mode muet de la sortie Windows","START_SPOOLER":"Démarrer le spouleur d’impression Windows","STOP_DEMO":"Arrêter le processus de charge AIMS","RESTART_DEMO":"Redémarrer le service HTTP AIMS",
           "RESTORE_TEST_HOST":"Neutraliser la ligne de test AIMS dans hosts","EXAMEN":"Intervention à réaliser par le technicien"}
SOURCE = {"MANUAL":"Utilisateur", "MONITOR":"Surveillance automatique"}


def status(value):
    return STATUS.get(value, value or "Inconnu")


def stamp(value):
    if not value:
        return "—"
    try:
        return datetime.fromisoformat(str(value).replace("Z","+00:00")).astimezone().strftime("%d/%m/%Y %H:%M:%S")
    except ValueError:
        return str(value)


def label(key):
    return LABELS.get(key, key.replace("_"," ").capitalize())


def value_text(value):
    if value is None:
        return "Non mesuré"
    if isinstance(value,bool):
        return "Oui" if value else "Non"
    if isinstance(value,list):
        return ", ".join(value_text(v) for v in value) or "Aucun"
    if isinstance(value,dict):
        return " · ".join(f"{label(k)} : {value_text(v)}" for k,v in value.items() if k not in HIDDEN) or "Aucun relevé"
    return str(value) if value != "" else "—"


def table(rows):
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")


def readable(values):
    """Un tableau de mesures simples et des tableaux nommés pour les collections."""
    simple = []
    complex_values = []
    for k,v in values.items():
        if k in HIDDEN:
            continue
        if isinstance(v, dict) or (isinstance(v, list) and v and isinstance(v[0],(list,dict))):
            complex_values.append((k,v))
        else:
            simple.append({"Mesure":label(k),"Observation":value_text(v)})
    table(simple)
    for k,v in complex_values:
        st.markdown(f"**{label(k)}**")
        if isinstance(v,dict):
            readable(v)
        elif isinstance(v[0],dict):
            table([{label(a):value_text(b) for a,b in rec.items() if a not in HIDDEN} for rec in v])
        elif k=="top":
            table([{"Processus":r[2],"PID":r[1],"CPU cumulé (%)":r[0]} for r in v if len(r)>=3])
        else:
            table([{"Observation":value_text(r)} for r in v])


def evidence(agents):
    if not agents:
        st.caption("Aucune mesure enregistrée à cette étape.")
        return
    for key,name in AGENTS.items():
        sample = agents.get(key)
        if not sample:
            st.caption(f"{name} · non sollicité pour cette vérification ciblée")
            continue
        with st.expander(f"{name} · {STATES.get(sample.get('statut'), 'Relevé')}"):
            st.caption(stamp(sample.get("date")))
            if sample.get("erreur"):
                st.write(sample["erreur"])
            measures = dict(sample.get("mesures",{}))
            if key == "reseau" and "dns" in measures:
                measures["ancienne_resolution"] = measures.pop("dns")
            readable(measures)


def observations(values):
    if values:
        for v in values:
            st.markdown("• " + str(v))


def spooler_state(agents):
    services = agents.get("systeme", {}).get("mesures", {}).get("services") or []
    return next((s.get("etat") for s in services if s.get("service") == "Spooler"), None)


def show_plan(d):
    plan = d.get("plan") or {}
    if d.get("erreur"):
        st.error("Échec du traitement · " + d["erreur"])
    if not plan:
        st.info("Le diagnostic apparaîtra ici après la collecte.")
        return
    with st.container(key="panel_diagnostic"):
        st.subheader("Diagnostic")
        design.finding(plan.get("cause") or "Cause à établir.")
        is_print_incident = (d.get("signature") or {}).get("code") == "spouleur_arrete"
        measured = spooler_state(d.get("indices") or {})
        if measured and is_print_incident:
            design.service_evidence("Spooler", str(measured).capitalize())
        elif plan.get("preuves"):
            observations(plan["preuves"])
        st.caption(" · ".join(v for v in (d.get("origine"), d.get("modele"),
                   "Priorité " + plan["priorite"] if plan.get("priorite") else "") if v))
        if d.get("erreur_llm"):
            st.caption("Appel au modèle en échec · " + d["erreur_llm"])
        if d.get("tentatives_llm"):
            with st.expander("Appels aux modèles pour cette analyse"):
                for call in d["tentatives_llm"]:
                    st.text(f"{call['fournisseur']} / {call['modele']} · {call['resultat']}")
    if plan.get("verification"):
        with st.container(key="panel_check"):
            st.subheader("Contrôle après intervention")
            if is_print_incident:
                st.markdown("**1 · Vérifier le service Windows**")
                st.write("Le spouleur doit apparaître en cours d’exécution.")
                st.markdown("**2 · Confirmer une impression**")
                st.write("Ouvrir le PDF créé ou vérifier que la page est sortie de l’imprimante, puis consigner le résultat.")
            else:
                st.write(plan["verification"])
    with st.expander("Plan détaillé et précautions"):
        if plan.get("preuves"):
            st.markdown("**Indices retenus**")
            observations(plan["preuves"])
        if plan.get("incertitude"):
            st.caption("Limites de l’analyse · " + plan["incertitude"])
        if is_print_incident and plan.get("verification"):
            st.caption("Contrôle prévu dans le dossier · " + plan["verification"])
        for i, step in enumerate(plan.get("etapes_technicien", []), 1):
            st.write(f"{i}. " + re.sub(r"^\s*\d+[.)]\s*", "", step))
        if plan.get("controles_complementaires"):
            st.markdown("**Contrôles complémentaires retenus par le modèle**")
            observations(plan["controles_complementaires"])
        observations(plan.get("preconditions"))
        if plan.get("risque"):
            st.write(plan["risque"])


def result_panel(row):
    d = row.get("data",{})
    out = row.get("resolution") or d.get("resolution") or {}
    if out:
        show = st.success if out.get("resultat")=="résolu" else st.warning
        show("Résultat " + str(out.get("resultat","enregistré")) + " · Intervention " + out.get("mode",""))
        if out.get("cause_confirmee"):
            st.write("Cause retenue à la clôture · " + out["cause_confirmee"])
        if out.get("intervention"):
            st.write(out["intervention"])
        if out.get("controle"):
            st.write("Contrôle · " + out["controle"])
        if out.get("acteur"):
            st.caption(out["acteur"] + " · " + stamp(out.get("date")))
    elif row["status"]=="REFUSED" and d.get("reply"):
        st.warning("Motif du refus · " + d["reply"]["note"])
    elif row["status"]=="MANUAL_IN_PROGRESS":
        st.info("Intervention en cours · " + (row.get("assignee") or "Technicien"))
        if d.get("confirmation_utilisateur_requise"):
            st.write(d.get("controle","Confirmer le résultat de l’impression."))
    elif d.get("controle"):
        st.write("Dernier contrôle · " + d["controle"])


def comparison(d):
    later = d.get("controle_manuel",{}).get("apres") or d.get("apres",{})
    if not later:
        return
    def extract(agents):
        system = agents.get("systeme",{}).get("mesures",{})
        net = agents.get("reseau",{}).get("mesures",{})
        service = net.get("service_local",{})
        site = net.get("cible",{})
        return {"CPU machine (%)":system.get("cpu"),"RAM (%)":system.get("ram"),"Disque (%)":system.get("disque"),
                "Service Windows Spooler":spooler_state(agents),
                "Service AIMS accessible":service.get("accessible",net.get("local_service_accessible",net.get("accessible"))),
                "Adresses du site":site.get("adresses",net.get("dns_resolution")),
                "Entrée hosts":net.get("hosts",{}).get("entrees"),
                "Code HTTPS du site":site.get("code",net.get("http_status"))}
    before,after=extract(d.get("indices",{})),extract(later)
    st.markdown("**Mesures avant et après intervention**")
    table([{"Contrôle":k,"Avant":value_text(before[k]),"Après":value_text(after[k])}
           for k in before if before[k] is not None or after[k] is not None])


def timeline(events):
    if not events:
        st.caption("Aucun événement enregistré.")
    table([{"Date":stamp(e["time"]),"Acteur":e["actor"],"Événement":status(e["event"]),
            "Détail":e.get("detail") or "—"} for e in events])
