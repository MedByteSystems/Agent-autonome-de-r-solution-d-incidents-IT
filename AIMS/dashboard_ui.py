"""Analyse des dossiers visibles et mesures instantanées du poste."""
from collections import Counter
from datetime import date, datetime, timedelta

import streamlit as st
from report_ui import status, stamp


def activity(rows, days, category, today):
    start = today - timedelta(days=days-1)
    selected, counts = [], Counter()
    for row in rows:
        day = datetime.fromisoformat(row["created"].replace("Z","+00:00")).astimezone().date()
        if start <= day <= today and (category == "Toutes" or row["kind"] == category):
            selected.append(row)
            counts[day] += 1
    dates = [start + timedelta(days=i) for i in range(days)]
    return selected, [{"Jour":day.isoformat(),"Dossiers":counts[day]} for day in dates]


def chart(data, encoding, title, key, color, height):
    spec = {"mark":{"type":"bar","color":color,"cornerRadiusEnd":3},
            "encoding":encoding,"config":{"view":{"stroke":None},
            "axis":{"domain":False,"ticks":False,"gridColor":"#e0e9e7","labelPadding":6}}}
    st.vega_lite_chart(data, spec, key=key, width="stretch", height=height, alt=title)


def render(rows, info, open_case, user, role):
    with st.container(key="panel_filters"):
        period, category_col = st.columns(2)
        days = period.selectbox("Période de création",[7,30,90],index=1,format_func=lambda d:f"{d} derniers jours")
        category = category_col.selectbox("Catégorie d’incident",["Toutes"]+sorted({r["kind"] for r in rows}))
    selected, trend = activity(rows, days, category, date.today())
    counts = Counter(r["status"] for r in selected)
    for col, label, n in zip(st.columns(4), ("Dossiers créés","À approuver","Résolus","Non résolus"),
                             (len(selected),counts["WAITING_APPROVAL"],counts["RESOLVED"],counts["UNRESOLVED"])):
        col.metric(label,n)
    if selected:
        with st.container(key="panel_signalements"):
            st.subheader("Évolution des signalements")
            st.caption("Dossiers créés chaque jour par les utilisateurs ou par la surveillance.")
            chart(trend,{"x":{"field":"Jour","type":"ordinal","title":None,
                              "axis":{"labelAngle":0,"values":[r["Jour"] for r in trend[::max(1,days//6)]],
                                      "labelExpr":"slice(datum.label,8,10) + '/' + slice(datum.label,5,7)"}},
                         "y":{"field":"Dossiers","type":"quantitative","title":None,"axis":{"tickMinStep":1}},
                         "tooltip":[{"field":"Jour","type":"ordinal"},{"field":"Dossiers","type":"quantitative"}]},
                  "Signalements par jour","trend","#167d73",145)
        for col, field, title, color in zip(st.columns(2),("kind","status"),
                ("Incidents par catégorie","État actuel des dossiers"),("#168377","#47758a")):
            with col, st.container(key="panel_"+field):
                st.subheader(title)
                values = Counter(r[field] for r in selected)
                data = [{"Libellé":status(k) if field=="status" else k,"Nombre":n} for k,n in values.most_common()]
                chart(data,{"x":{"field":"Nombre","type":"quantitative","title":None,"axis":{"tickMinStep":1}},
                            "y":{"field":"Libellé","type":"nominal","sort":"-x","title":None,"axis":{"labelLimit":180}},
                            "tooltip":[{"field":"Libellé","type":"nominal"},{"field":"Nombre","type":"quantitative"}]},
                      title,field,color,max(105,27*len(data)+22))
    else:
        st.info("Aucun dossier créé pour cette période et cette catégorie.")

    with st.container(key="panel_cases_now"):
        st.subheader("Dossiers à traiter maintenant")
        st.caption("Toutes périodes et catégories · décisions en attente en premier, puis dossiers à prendre en charge.")
        queue = [r for r in rows if r["status"] in {"WAITING_APPROVAL","ESCALATED","FAILED","UNRESOLVED"}
                 and (role=="ADMIN" or r.get("assignee") in (None,"",user))]
        queue.sort(key=lambda r:(r["status"]!="WAITING_APPROVAL",r["created"]))
        if queue:
            row = st.selectbox(f"Dossier à consulter ({len(queue)})",queue,
                        format_func=lambda r:f"{status(r['status'])} · {r['description'][:95]} · {r['id'][:8]}")
            st.caption(f"{row['kind']} · {stamp(row['created'])} · {row.get('assignee') or 'À attribuer'}")
            open_case(row["id"],"dash_open","Consulter ce dossier")
        else:
            st.write("Aucun dossier en attente de votre intervention.")

    with st.container(key="panel_health"):
        st.subheader("État actuel du poste")
        st.caption("Mesures à l’actualisation · surveillance " + ("activée" if info["actif"] else "désactivée")
                   + " · dernier passage " + stamp(info["monitoring"]))
        for col,key,label in zip(st.columns(3),("cpu","ram","disque"),("Processeur","Mémoire","Disque")):
            value = info["mesures"][key]
            col.markdown(f"**{label}** · {value:g} %")
            col.progress(max(0.,min(1.,value/100.)))
        access = "Modèle local" if info["fournisseur"]=="ollama" else ("Clé configurée" if info["cle_configuree"] else "Clé absente")
        st.caption(f"Modèle configuré · {info['fournisseur']} / {info['modele']} · {access}")
