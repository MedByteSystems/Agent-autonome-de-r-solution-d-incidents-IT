import os
from dashboard_ui import render as render_dashboard
from urllib.parse import urlencode

import httpx
import streamlit as st
import ari_design as design
from report_ui import (ACTIONS, SOURCE, STATUS, comparison, evidence, observations,
                       result_panel, show_plan, stamp, status, table, timeline)

API = os.getenv("API_URL", "http://127.0.0.1:8765").rstrip("/")
KINDS = ["Réseau","Application","Windows","Mise à jour","Matériel","Impression","Audio",
         "CPU","RAM","Disque","Service","Sécurité","Autre"]
ROLES = {"USER":"Utilisateur","TECHNICIAN":"Technicien","ADMIN":"Administrateur"}
st.set_page_config(page_title="ARI · Assistance aux postes de travail", page_icon=":material/support_agent:", layout="wide")
design.init()
s = st.session_state


def call(path, payload=None):
    headers = {"Authorization":"Bearer " + s["token"]} if s.get("token") else {}
    try:
        response = httpx.request("GET" if payload is None else "POST",API+path,json=payload,headers=headers,
                                 timeout=65 if path.endswith("/recheck") else 15,trust_env=False)
    except httpx.HTTPError as exc:
        st.error(f"L’API locale ne répond pas ({type(exc).__name__}). Vérifiez le terminal AIMS.")
        st.stop()
    if response.is_error:
        try:
            message = response.json().get("detail","Demande refusée.")
        except ValueError:
            message = f"Erreur HTTP {response.status_code}"
        if isinstance(message,list):
            message = " · ".join(" ".join(str(k) for k in item.get("loc",[])[1:]) + " — " + item.get("msg","") for item in message)
        st.error(message)
        if response.status_code == 401:
            s.pop("token",None)
        st.stop()
    return response.json()


def jump(target, ident=None):
    s["next_page"] = target
    if ident is not None:
        s["next_case"] = ident
    st.rerun()


def title_of(row):
    return f"{row['kind']} · {row.get('description','')[:95]} · {row['id'][:7]}"


def open_case_link(ident, key, label="Ouvrir le dossier"):
    if st.button(label,key=key):
        jump(inbox,ident)


def incident_list(rows, page_key):
    c1,c2,c3 = st.columns([2,1,1])
    term = c1.text_input("Rechercher un symptôme, un nom ou un dossier",key=page_key+"_q").strip().casefold()
    group = c2.selectbox("Catégorie",["Toutes"]+sorted({r["kind"] for r in rows}),key=page_key+"_kind")
    state = c3.selectbox("État",["Tous"]+sorted({r["status"] for r in rows}),format_func=status,key=page_key+"_state")
    return [r for r in rows if (group=="Toutes" or group==r["kind"]) and (state=="Tous" or state==r["status"])
            and term in " ".join(str(r.get(k) or "") for k in ("id","description","assignee","kind","owner")).casefold()]


def decision_form(row):
    ident = row["id"]
    rev = {"revision":row["revision"]}
    d = row["data"]
    state = row["status"]
    path = "/incidents/" + ident
    if row.get("assignee") and row["assignee"] != s.get("name"):
        st.caption("Dossier attribué à " + row["assignee"])
        return
    if state == "WAITING_APPROVAL" and d.get("ticket"):
        if any(r["ticket"] == d["ticket"] for r in row.get("decisions",[])):
            st.info("Décision enregistrée. Actualisez pour suivre son traitement.")
            return
        st.subheader("Décision du technicien")
        option = d.get("option") or {}
        action = option.get("action")
        automatic = action in ACTIONS and action != "EXAMEN"
        if automatic:
            with st.container(key="action_glyph"):
                st.markdown(":material/print:" if action == "START_SPOOLER" else ":material/build:")
            st.markdown("#### " + ACTIONS[action])
        st.write(option.get("motif") or "Choisissez la suite de l’intervention.")
        with st.form("decision_" + d["ticket"], border=False, enter_to_submit=False):
            with st.expander("Commentaire ou motif de refus"):
                note = st.text_input("Commentaire (motif obligatoire pour un refus)")
            auto = automatic and st.form_submit_button(
                "Autoriser la correction automatique", type="primary", width="stretch")
            manual = st.form_submit_button("Intervenir manuellement",
                        type="secondary" if automatic else "primary", width="stretch")
            refuse = st.form_submit_button("Refuser l’intervention", width="stretch")
        if auto or manual or refuse:
            if refuse and not note.strip():
                st.warning("Indiquez le motif dans « Commentaire ou motif de refus ».")
                return
            choice = "auto" if auto else "manual" if manual else "refuse"
            call(path+"/decision",{**rev,"ticket":d["ticket"],"choice":choice,"note":note})
            st.rerun()
    elif state in {"ESCALATED","FAILED","UNRESOLVED"}:
        if st.button("Prendre en charge manuellement",key="take_"+ident):
            call(path+"/assign",rev)
            st.rerun()
    if state == "MANUAL_IN_PROGRESS":
        st.markdown("#### Compte rendu d’intervention")
        if st.button("Relever à nouveau les mesures",key="check_"+ident):
            with st.spinner("Contrôle en cours…"):
                call(path+"/recheck",rev)
            st.rerun()
        control = d.get("controle_manuel",{})
        if control:
            st.info(stamp(control["date"]) + " · " + control["detail"])
        with st.form("outcome_"+ident+str(row["revision"])):
            cause_finale = st.text_input("Cause constatée pendant l’intervention (si établie)",max_chars=1000)
            note = st.text_area("Intervention réellement effectuée",max_chars=2000)
            proof = st.text_area("Contrôle effectué et résultat observé",max_chars=1500)
            result = st.radio("Résultat du contrôle",["Non résolu","Résolu"],horizontal=True)
            if st.form_submit_button("Enregistrer le résultat",type="primary"):
                call(path+"/outcome",{**rev,"resolved":result=="Résolu","intervention":note,"verification":proof,"cause_confirmee":cause_finale})
                st.rerun()
    if state in {"REFUSED","UNRESOLVED","ESCALATED","FAILED","RESOLVED","MANUAL_IN_PROGRESS"}:
        with st.expander("Demander une nouvelle analyse"):
            with st.form("reopen_"+ident):
                note = st.text_input("Motif ou nouvel indice")
                if st.form_submit_button("Relancer le diagnostic"):
                    call(path+"/reopen",{**rev,"note":note})
                    st.rerun()


def case_detail(row):
    ident, d = row["id"], row["data"]
    signature = d.get("signature") or {}
    heading = "Impression impossible" if signature.get("code") == "spouleur_arrete" else row["kind"]
    state_label = "À approuver" if row["status"] == "WAITING_APPROVAL" else status(row["status"])
    meta = f"{SOURCE.get(row['source'], row['source'])} · {row['owner']}   /   {stamp(row['created'])}   /   Analyse {row['revision']}"
    design.case_heading(heading, row["description"], meta, state_label, row["status"])
    if d.get("question") and row["status"]=="WAITING_APPROVAL" and row["owner"]==s.get("name"):
        with st.form("precision_"+ident+str(row["revision"])):
            note=st.text_input(d["question"],max_chars=1200)
            if st.form_submit_button("Préciser et reprendre le diagnostic"):
                call("/incidents/"+ident+"/precision",{"revision":row["revision"],"note":note})
                st.rerun()
    if role=="USER":
        st.info(d.get("diagnostic") or "La recherche de précédents et le diagnostic peuvent être suivis ici.")
        if row.get("assignee"):
            st.write("Technicien responsable · " + row["assignee"])
        if d.get("resultat"):
            st.write("Résultat communiqué · " + d["resultat"] + " · " + str(d.get("mode") or ""))
        return
    result_panel(row)
    main, measures, memory, trace = st.tabs(["Intervention","Mesures des agents","Précédents","Chronologie"])
    with main:
        if role == "TECHNICIAN":
            left, right = st.columns([1.35, 1], gap="medium")
            with right, st.container(key="panel_decision"):
                if row["status"] != "WAITING_APPROVAL":
                    st.subheader("Suivi de l’intervention")
                decision_form(row)
        else:
            left = st.container()
        with left:
            if row["status"]=="RESOLVED":
                comparison(d)
            show_plan(d)
            if d.get("question"):
                st.info("Précision à demander · "+d["question"])
            if d.get("investigation"):
                with st.expander("Pourquoi ces agents ont été sollicités"):
                    for step in d["investigation"]:
                        st.write(step["agent"]+" · "+step["outil"]+" · "+step["cible"])
                        st.caption(step["raison"]+" · "+step["releve"]["statut"])
                        from report_ui import readable
                        readable(step["releve"].get("mesures",{}))
            if row.get("assignee"):
                st.caption("Technicien responsable · " + row["assignee"])
    with measures:
        evidence(d.get("indices",{}))
        after = d.get("controle_manuel",{}).get("apres") or d.get("apres",{})
        if after:
            st.markdown("#### Après l’intervention")
            comparison(d)
            evidence(after)
    with memory:
        matches = d.get("memoire",[])
        if not matches and not d.get("precedents"):
            st.info("Aucun précédent résolu retenu pour ce signalement." if "memoire" in d else "Aucun rapprochement enregistré à cette étape.")
        for i,m in enumerate(matches):
            with st.container(border=True):
                st.markdown("**" + m["categorie"] + " · " + stamp(m["date"]) + "**")
                st.write(m["description"])
                if m["id"] == d.get("reutilise"):
                    st.success("Indice confirmé sur la machine actuelle. Solution antérieure consultée.")
                if m.get("mots"):
                    st.caption("Termes communs · " + ", ".join(m["mots"]))
                res = m["resolution"]
                if res.get("cause_confirmee"):
                    st.write("Cause constatée à la clôture · " + res["cause_confirmee"])
                st.write("Intervention passée · " + (res.get("intervention") or "Non renseignée"))
                st.write("Contrôle passé · " + (res.get("controle") or "Non renseigné"))
                open_case_link(m["id"],f"prev_{ident}_{i}","Consulter ce précédent")
        if not matches:
            for i,old_id in enumerate(d.get("precedents",[])):
                open_case_link(old_id,f"oldprev_{ident}_{i}","Consulter le précédent "+old_id[:8])
    with trace:
        timeline(row["historique"])
        if d.get("interventions"):
            st.markdown("**Comptes rendus du technicien**")
            table([{"Date":stamp(a["date"]),"Technicien":a["acteur"],"Résultat":a["resultat"],
                    "Cause constatée":a.get("cause_confirmee") or "—","Intervention":a["intervention"],"Contrôle":a["controle"]}
                   for a in d["interventions"]])
        for index,cycle in enumerate(d.get("cycles",[]),1):
            with st.expander(f"Contrôle de la tentative {index} · " + ("réussi" if cycle.get("succes") else "à reprendre")):
                st.write(ACTIONS.get(cycle.get("action"),"Action non renseignée"))
                if cycle.get("controle"):
                    st.write(cycle["controle"])
                if cycle.get("execution"):
                    execution = cycle["execution"]
                    st.write(execution.get("texte","") if isinstance(execution,dict) else execution)
                comparison({"indices":cycle.get("avant",{}),"apres":cycle.get("apres",{})})
        for saved in row.get("archives",[]):
            with st.expander(f"Analyse archivée {saved['revision']} · {status(saved['status'])}"):
                old = saved["data"]
                st.write(old.get("plan",{}).get("cause","Aucun diagnostic conservé."))
                steps = old.get("plan",{}).get("etapes_technicien",[])
                observations(steps)
                result_panel({"data":old,"status":saved["status"]})
                comparison(old)
                evidence(old.get("indices",{}))


if not s.get("token"):
    with st.sidebar:
        design.brand("Assistance aux postes de travail")
    _, center, _ = st.columns([1,3,1])
    with center, st.container(key="panel_login"):
        st.title("Connexion à ARI")
        with st.form("login", border=False):
            user = st.text_input("Identifiant")
            password = st.text_input("Mot de passe", type="password")
            if st.form_submit_button("Se connecter", type="primary", width="stretch"):
                s.update(call("/auth/login", {"name":user, "password":password}))
                st.rerun()
    st.stop()

role = s["role"]
inbox = "Mes demandes" if role == "USER" else "Incidents"
pages = [inbox, "Déclarer un incident"]
if role in {"TECHNICIAN","ADMIN"}:
    pages.extend(["Historique et mémoire","Supervision"])
if role == "ADMIN":
    pages = ["Supervision"] + [p for p in pages if p != "Supervision"] + ["Comptes","Monitoring","Audit"]
if "next_page" in s:
    s["nav"] = s.pop("next_page")
if "next_case" in s:
    s["opened_case"] = s.pop("next_case")
icons = {inbox:"inbox", "Déclarer un incident":"add_circle", "Supervision":"monitoring",
         "Historique et mémoire":"history", "Comptes":"group", "Monitoring":"tune", "Audit":"receipt_long"}
with st.sidebar:
    design.brand("Espace " + ROLES[role].lower())
    page = st.radio("Navigation", pages, key="nav", label_visibility="collapsed",
                    format_func=lambda p: f":material/{icons[p]}:  {p}")
    st.divider()
    design.account(s.get("name", ""))
    if st.button("Se déconnecter", width="stretch"):
        call("/auth/logout",{})
        s.clear()
        st.rerun()
if page != inbox:
    s.pop("opened_case", None)
if page != inbox or not s.get("opened_case"):
    st.title("Incidents à traiter" if page == inbox and role == "TECHNICIAN" else page)

if page == inbox:
    if s.get("opened_case"):
        ident = s["opened_case"]
        back, refresh = st.columns([3, 1])
        if back.button(inbox + "  /  Dossier " + ident[:8], icon=":material/arrow_back:",
                       help="Revenir à la liste des dossiers"):
            del s["opened_case"]
            st.rerun()
        refresh.button("Actualiser", icon=":material/refresh:", key="refresh_case")
        case_detail(call("/incidents/" + ident))
    else:
        all_rows = call("/incidents")
        if role == "TECHNICIAN":
            all_rows.sort(key=lambda r: r["status"] != "WAITING_APPROVAL")
        c1, c2, c3 = st.columns(3)
        c1.metric("Dossiers", len(all_rows))
        c2.metric("À approuver", sum(r["status"] == "WAITING_APPROVAL" for r in all_rows))
        c3.metric("Résolus", sum(r["status"] == "RESOLVED" for r in all_rows))
        with st.container(key="panel_queue"):
            c1, c2 = st.columns([3,1])
            c1.subheader("Dossiers")
            c2.button("Actualiser", icon=":material/refresh:")
            rows = incident_list(all_rows, "queue")
            if not rows:
                st.info("Aucun dossier pour cette sélection.")
                if not all_rows and role == "USER" and st.button("Déclarer mon premier incident", type="primary"):
                    jump("Déclarer un incident")
            else:
                chunk = 8
                total = (len(rows) + chunk - 1) // chunk
                n = st.selectbox("Page des dossiers", range(1,total+1)) if total > 1 else 1
                for r in rows[(n-1)*chunk:n*chunk]:
                    st.divider()
                    brief, action_col = st.columns([3,1])
                    brief.write(r["description"])
                    brief.caption(f"{r['kind']} · {status(r['status'])} · {r['owner']} · {stamp(r['created'])}")
                    with action_col:
                        open_case_link(r["id"],"open_"+r["id"],"Ouvrir le dossier")
elif page=="Déclarer un incident":
    with st.form("new"):
        kind = st.selectbox("Catégorie",KINDS,index=KINDS.index("Autre"))
        desc = st.text_area("Qu’observez-vous sur ce PC ?",max_chars=1500,
                            placeholder="Application ou site concerné, message exact, heure et opération qui échoue.")
        st.caption("Les symptômes et des observations filtrées peuvent être envoyés au fournisseur IA. Évitez toute donnée confidentielle.")
        if st.form_submit_button("Créer le dossier",type="primary"):
            ident = call("/incidents",{"kind":kind,"description":desc})
            jump(inbox,ident)
elif page=="Historique et mémoire":
    rows = incident_list(call("/incidents"),"hist")
    if not rows:
        st.info("Aucun dossier pour ces filtres.")
    else:
        table([{"Catégorie":r["kind"],"Signalement":r["description"],"État":status(r["status"]),
                "Ouvert le":stamp(r["created"]),"Origine":SOURCE.get(r["source"],r["source"]),
                "Responsable":r["assignee"] or "—"} for r in rows])
        selected=st.selectbox("Dossier à consulter",rows,format_func=title_of)
        open_case_link(selected["id"],"history_open","Consulter les mesures, l’intervention et le résultat")
elif page=="Supervision":
    st.button("Actualiser les mesures")
    render_dashboard(call("/incidents"), call("/dashboard"), open_case_link, s.get("name"), role)
    with st.expander("Processus et service témoins"):
        if st.button("Démarrer la charge CPU témoin"):
            call("/demo/cpu",{})
            st.success("Charge démarrée.")
        if st.button("Arrêter le service HTTP témoin"):
            call("/demo/service",{})
            st.success("Service témoin arrêté.")
elif page=="Audit":
    search = st.text_input("Rechercher dans les événements et les signalements",key="audit_q")
    number = st.number_input("Page",min_value=1,value=1,step=1)
    rows = call("/audit?"+urlencode({"q":search,"offset":(number-1)*100}))
    if not rows:
        st.info("Aucun événement sur cette page.")
    else:
        table([{"Date":stamp(r["time"]),"Acteur":r["actor"],"Événement":status(r["event"]),
                "Incident":(r["kind"]+" · "+r["description"]) if r.get("kind") else "Administration",
                "Détail":r.get("detail") or "—","État actuel":status(r["status"]) if r.get("status") else "—"} for r in rows])
        linked=[r for r in rows if r.get("kind")]
        if linked:
            selected=st.selectbox("Événement lié à un incident",range(len(linked)),format_func=lambda i:
                stamp(linked[i]["time"])+" · "+status(linked[i]["event"])+" · "+linked[i]["description"][:60])
            open_case_link(linked[selected]["incident"],"audit_open","Ouvrir le dossier de cet événement")
elif page=="Comptes":
    table([{"Identifiant":r["name"],"Rôle":ROLES[r["role"]],"Actif":"Oui" if r["active"] else "Non"} for r in call("/users")])
    with st.form("account"):
        username=st.text_input("Identifiant à créer ou modifier")
        account_role=st.selectbox("Rôle",list(ROLES),format_func=lambda k:ROLES[k])
        active=st.checkbox("Compte actif",True)
        pw=st.text_input("Nouveau mot de passe (10 caractères minimum, vide pour conserver)",type="password")
        if st.form_submit_button("Enregistrer le compte"):
            call("/users",{"name":username,"role":account_role,"active":active,"password":pw})
            st.rerun()
elif page=="Monitoring":
    cfg=call("/settings")
    with st.form("monitoring"):
        for k,title,lo,hi in [("cpu","Seuil CPU (%)",1,100),("ram","Seuil RAM (%)",1,100),
                ("disque","Seuil disque (%)",1,100),("intervalle","Intervalle entre contrôles (secondes)",2,300),
                ("consecutives","Mesures consécutives avant ouverture",1,20)]:
            cfg[k]=st.number_input(title,min_value=lo,max_value=hi,value=cfg[k])
        cfg["actif"]=st.checkbox("Surveillance activée",cfg["actif"])
        st.caption("Le même nombre de contrôles consécutifs s’applique au service AIMS et aux sondes activées ci-dessous.")
        sites = [""] + cfg.pop("sites_disponibles",[])
        cfg["site_suivi"]=st.selectbox("Site dont AIMS surveille automatiquement l’accessibilité",sites,
            index=sites.index(cfg["site_suivi"]) if cfg["site_suivi"] in sites else 0,
            format_func=lambda x:x or "Aucun")
        cfg["intervalle_site"]=st.number_input("Intervalle minimal entre deux contrôles du site (secondes)",
                                               min_value=15,max_value=3600,value=cfg["intervalle_site"])
        cfg["surveiller_spouleur"]=st.checkbox("Signaler quand le spouleur d’impression Windows est arrêté",cfg["surveiller_spouleur"])
        if st.form_submit_button("Enregistrer les réglages"):
            call("/settings",cfg)
            st.success("Réglages enregistrés.")
