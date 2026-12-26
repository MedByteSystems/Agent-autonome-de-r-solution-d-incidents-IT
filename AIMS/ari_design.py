"""Présentation de l’interface ARI. Les valeurs provenant des dossiers restent du texte."""
from html import escape

import streamlit as st

CSS = """
<style>
:root{--ari-teal:#086961;--ari-ink:#142c32;--ari-mute:#4f676c;--ari-line:#d6dfdd}
.stMainBlockContainer{max-width:1480px;padding:4.5rem clamp(1.2rem,3vw,4rem) 3rem}
[data-testid=stSidebar]{background:#102c36;color:#ebf3f1}
[data-testid=stSidebar] [data-testid=stSidebarUserContent]{padding-top:1rem}
[data-testid=stSidebar] [data-testid=stRadio] [role=radiogroup]{gap:.25rem;width:100%;align-items:stretch}
[data-testid=stSidebar] [data-testid=stRadio] label{width:100%;border-radius:.55rem;padding:.65rem .75rem;margin:0;cursor:pointer}
[data-testid=stSidebar] [data-testid=stRadio] label:hover{background:#1c4048}
[data-testid=stSidebar] [data-testid=stRadio] label:has(input:checked){background:#17524f;box-shadow:inset 3px 0 #72d8b8}
[data-testid=stSidebar] [data-testid=stRadio] label:focus-within{outline:2px solid #85dec7}
[data-testid=stSidebar] [data-testid=stRadioOption]>div>div:first-child:not([data-testid]){display:none}
[data-testid=stSidebar] [data-testid=stRadio] label p{color:#e1eeed;font-size:.96rem}
.ari-brand{display:flex;align-items:center;gap:.85rem;font-weight:760;font-size:2.1rem;letter-spacing:.025em;line-height:1.2}
.ari-mark{display:inline-block;width:2.35rem;height:2.1rem;transform:skewY(-22deg);background:linear-gradient(to top,#3c9e95 0 17%,transparent 17% 31%,#60c4ae 31% 49%,transparent 49% 62%,#b0eed9 62% 81%,transparent 81%);border-radius:.12rem}
.ari-role{color:#c2d9da;font-size:.95rem;margin:.85rem 0 2rem}
.ari-account{display:flex;align-items:center;gap:.65rem;margin:.8rem 0;color:#eff8f5;font-weight:600;overflow-wrap:anywhere}
.ari-avatar{background:#cfece3;color:#164c45;border-radius:100%;display:inline-grid;place-items:center;width:2.3rem;height:2.3rem;font-size:.83rem}
.ari-head{display:flex;align-items:center;gap:1rem;flex-wrap:wrap}
.stApp .ari-head h1{color:var(--ari-ink);font-size:clamp(2rem,3.5vw,3.3rem);letter-spacing:-.045em;line-height:1.12;margin:0;padding:0;font-weight:740}
.ari-pill{display:inline-flex;padding:.28rem .67rem;border-radius:999px;font-size:.83rem;font-weight:680;letter-spacing:0;color:#245355;background:#e5efef}
.ari-wait{background:#ffe4a9;color:#704300}.ari-ok{background:#d9eee4;color:#15563d}.ari-bad{background:#f9e1df;color:#7e302c}
.ari-quote{font-size:1.14rem;color:#324950;margin:.72rem 0 .4rem;white-space:pre-line;overflow-wrap:anywhere}
.ari-meta{font-size:.85rem;color:var(--ari-mute);margin:.2rem 0 1rem}
.ari-evidence{background:#e5f2eb;color:#184c40;padding:.7rem .9rem;border-radius:.6rem;margin:.45rem 0;display:flex;align-items:center;gap:.6rem;flex-wrap:wrap;font-size:.92rem}
.ari-evidence code{color:#174f43;background:#fff;padding:.16rem .4rem}
.ari-cause{font-size:clamp(1.15rem,1.7vw,1.65rem);letter-spacing:-.025em;line-height:1.38;font-weight:660;overflow-wrap:anywhere;margin:.15rem 0 .6rem}
.st-key-action_glyph [role=img]{display:inline-grid!important;place-items:center;width:2.55rem;height:2.55rem;border-radius:.7rem;background:#e6f2ec;color:#155d4d;font-size:1.25rem}
.stApp h2,.stApp h3{letter-spacing:-.035em;line-height:1.2}
[data-testid=stTabs] [role=tablist]{gap:clamp(.5rem,2.4vw,2rem);border-bottom:1px solid var(--ari-line)}
[data-testid=stTabs] [role=tab]{min-height:3rem;font-weight:600}
[data-testid=stTabs] [role=tabpanel]{padding-top:1rem}
.stMain [data-testid=stVerticalBlockBorderWrapper],.stMain [data-testid=stForm]{border-radius:.85rem}
.stMain div[class*=st-key-panel_]{background:#fff;border:1px solid var(--ari-line);border-radius:.9rem;padding:clamp(1rem,2vw,1.6rem)}
.stMain [data-testid=stMetric]{background:white;border:1px solid var(--ari-line);border-radius:.8rem;padding:1rem 1.25rem}
.stButton button,[data-testid=stFormSubmitButton] button{border-radius:.55rem;min-height:2.55rem;font-weight:600}
@media(max-width:700px){.stMainBlockContainer{padding-top:4.2rem}.ari-head{gap:.5rem}.ari-quote{font-size:1rem}}
</style>
"""

def init():
    st.html(CSS)


def brand(role):
    st.html('<div class="ari-brand"><span class="ari-mark" aria-hidden="true"></span>ARI</div>'
            f'<div class="ari-role">{escape(role)}</div>')


def account(name):
    initials = "".join(word[0] for word in name.split()[:2]).upper()
    st.html(f'<div class="ari-account"><span class="ari-avatar">{escape(initials)}</span>{escape(name)}</div>')


def case_heading(title, description, meta, status, state):
    tone = {"WAITING_APPROVAL":"wait","RESOLVED":"ok","FAILED":"bad","UNRESOLVED":"bad"}.get(state,"")
    st.html(f'<div class="ari-head"><h1>{escape(title)}</h1>'
            f'<span class="ari-pill ari-{tone}">{escape(status)}</span></div>'
            f'<div class="ari-quote">« {escape(description)} »</div>'
            f'<div class="ari-meta">{escape(meta)}</div>')


def finding(text):
    st.html(f'<div class="ari-cause">{escape(text)}</div>')


def service_evidence(name, state):
    st.html('<div class="ari-evidence"><strong>Agent système</strong>'
            f'<code>{escape(name)} · {escape(state)}</code><span>Mesure Windows</span></div>')
