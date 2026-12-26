import hashlib
import json
import logging
import secrets
import sqlite3
import threading
import time
from contextlib import asynccontextmanager, closing
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError

import db
import interventions
import knowledge
from network_checks import allowed_sites
import probes
import providers
from target import LocalService
from workflow import build

hasher = PasswordHasher()
KINDS = Literal["CPU","RAM","Disque","Réseau","Application","Windows","Mise à jour","Matériel",
                "Impression","Audio","Service","Sécurité","Autre"]
ROLE = Literal["USER","TECHNICIAN","ADMIN"]


def process_one(graph, row):
    ident, revision = row["id"], row["revision"]
    cfg = {"configurable":{"thread_id":f"v3:{ident}:{revision}"}}
    state = graph.get_state(cfg)
    paused = any(t.interrupts for t in state.tasks)
    if paused:
        data = state.values["data"]
        replies = db.run("select actor,choice,note from reviews where ticket=:t", t=data["ticket"])
        if not replies:
            if row["status"] != "WAITING_APPROVAL":
                db.save(ident, revision, "WAITING_APPROVAL", data, "Décision demandée",
                        data["option"]["motif"], f"{data['tentative']}:waiting")
            return
        inp = Command(resume=replies[0])
    elif state.values:
        if not state.next:
            return
        inp = None
    else:
        inp = {"id":ident, "revision":revision, "data":db.get(ident)["data"]}
    graph.invoke(inp, cfg)


def worker(graph, stop):
    while not stop.is_set():
        rows = db.run("""select id,revision,status from incidents where status in
                     ('QUEUED','DIAGNOSING','PLANNING','WAITING_APPROVAL','EXECUTING','VERIFYING')
                     and (status!='WAITING_APPROVAL' or exists(select 1 from reviews
                     where ticket=json_extract(incidents.data,'$.ticket'))) order by created""")
        for row in rows:
            if stop.is_set():
                break
            try:
                process_one(graph, row)
            except Exception as exc:
                logging.exception("Traitement AIMS interrompu pour %s", row["id"])
                actual = db.get(row["id"])
                if actual["revision"] == row["revision"] and actual["status"] in db.WORKING:
                    data = actual["data"]
                    data["erreur"] = type(exc).__name__
                    db.save(row["id"], row["revision"], "FAILED", data, "Échec technique", type(exc).__name__, "failed")
        stop.wait(.35)


@asynccontextmanager
async def lifespan(app):
    db.init()
    service = LocalService(db.ROOT)
    app.state.service = service
    (db.ROOT / "port").write_text(str(service.port))
    stop = threading.Event()
    with closing(sqlite3.connect(db.ROOT / "checkpoints.db", check_same_thread=False)) as conn:
        graph = build(service, SqliteSaver(conn))
        thread = threading.Thread(target=worker, args=(graph,stop), daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()
            service.close()


app = FastAPI(title="AIMS",lifespan=lifespan)


@app.exception_handler(db.Conflict)
async def conflict(request, exc):
    return JSONResponse(status_code=409, content={"detail":str(exc)})


@app.exception_handler(IntegrityError)
async def integrity(request, exc):
    return JSONResponse(status_code=409, content={"detail":"Une opération équivalente existe déjà. Actualisez la page."})


class Login(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class Account(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    role: ROLE
    active: bool = True
    password: str = Field(default="",max_length=256)


class Incident(BaseModel):
    kind: KINDS
    description: str = Field(min_length=1,max_length=1500)


class Settings(BaseModel):
    cpu: int = Field(ge=1,le=100)
    ram: int = Field(ge=1,le=100)
    disque: int = Field(ge=1,le=100)
    intervalle: int = Field(ge=2,le=300)
    consecutives: int = Field(ge=1,le=20)
    actif: bool
    site_suivi: str = Field(default="", max_length=253)
    intervalle_site: int = Field(default=60,ge=15,le=3600)
    surveiller_spouleur: bool = False


class Revision(BaseModel):
    revision: int = Field(ge=1)


class Decision(Revision):
    ticket: str = Field(min_length=1,max_length=150)
    choice: Literal["auto","manual","refuse"]
    note: str = Field(default="",max_length=1200)


class Outcome(Revision):
    resolved: bool
    cause_confirmee: str = Field(default="",max_length=1000)
    intervention: str = Field(min_length=3,max_length=2000)
    verification: str = Field(min_length=3,max_length=1500)


class Retry(Revision):
    note: str = Field(min_length=3,max_length=1200)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def identity(authorization: str = Header(default="")):
    rows = db.run("""select u.name,u.role from sessions s join users u on u.name=s.name
                     where token=:t and expires>:n and active=1""",
                  t=digest(authorization.removeprefix("Bearer ")),n=time.time())
    if not rows:
        raise HTTPException(401,"Connexion requise")
    return rows[0]


def require(user, *roles):
    if user["role"] not in roles:
        raise HTTPException(403,"Accès refusé")


def fetch(ident, user):
    try:
        result = db.get(ident)
    except IndexError:
        raise HTTPException(404,"Incident absent")
    if user["role"] == "USER" and result["owner"] != user["name"]:
        raise HTTPException(403,"Accès refusé")
    return result


@app.post("/auth/login")
def login(form:Login):
    rows = db.run("select * from users where name=:n and active=1",n=form.name)
    try:
        if not rows or not hasher.verify(rows[0]["hash"],form.password):
            raise ValueError()
    except (VerificationError,ValueError):
        db.audit(form.name,"Connexion refusée")
        raise HTTPException(401,"Identifiants invalides")
    token = secrets.token_urlsafe(32)
    db.run("insert into sessions values(:t,:n,:e)",t=digest(token),n=form.name,e=time.time()+28800)
    db.audit(form.name,"Connexion")
    return {"token":token,"role":rows[0]["role"],"name":form.name}


@app.post("/auth/logout")
def logout(u=Depends(identity),authorization:str=Header()):
    db.run("delete from sessions where token=:t",t=digest(authorization.removeprefix("Bearer ")))
    return True


@app.get("/users")
def users(u=Depends(identity)):
    require(u,"ADMIN")
    return db.run("select name,role,active from users order by name")


@app.post("/users")
def account(f:Account,u=Depends(identity)):
    require(u,"ADMIN")
    if f.name == u["name"] and (not f.active or f.role!="ADMIN"):
        raise HTTPException(409,"Compte administrateur actif requis")
    with db.write() as c:
        old = db.query(c,"select hash from users where name=:n",n=f.name)
        if (not old or f.password) and len(f.password)<10:
            raise HTTPException(422,"Mot de passe de 10 caractères minimum")
        h = hasher.hash(f.password) if f.password else old[0]["hash"]
        db.query(c,"insert or replace into users values(:n,:h,:r,:a)",n=f.name,h=h,r=f.role,a=int(f.active))
        db.query(c,"delete from sessions where name=:n",n=f.name)
        db.record(c,u["name"],"Compte mis à jour",detail=f"{f.name} · {f.role} · " + ("actif" if f.active else "désactivé"))
    return True


@app.post("/incidents")
def create(f:Incident,u=Depends(identity)):
    desc = f.description.strip()
    if not desc:
        raise HTTPException(422,"Décrivez le symptôme.")
    return db.create(u["name"],f.kind,desc,"MANUAL")


@app.get("/incidents")
def incidents(u=Depends(identity)):
    return db.run("""select id,kind,description,source,created,coalesce(updated,created) updated,status,owner,assignee
                     from incidents where owner=:n or :r!='USER' order by created desc,rowid desc""",n=u["name"],r=u["role"])


@app.get("/incidents/{ident}")
def detail(ident:str,u=Depends(identity)):
    row = fetch(ident,u)
    d = row["data"]
    if u["role"] == "USER":
        result = knowledge.resolution(row)
        row["data"] = {"diagnostic":d.get("plan",{}).get("message_utilisateur") or d.get("plan",{}).get("cause"),
                       "question":d.get("question"), "resultat":result.get("resultat"), "mode":result.get("mode")}
    else:
        row["historique"] = db.history(ident)
        row["archives"] = [{**a, "data":json.loads(a["data"])} for a in
                          db.run("select revision,at,status,data from archived_runs where incident=:i order by revision desc",i=ident)]
        row["decisions"] = db.run("select actor,choice,note,at,ticket from reviews where incident=:i order by at",i=ident)
        row["resolution"] = knowledge.resolution(row)
    return row


def tech(ident, user):
    require(user,"TECHNICIAN")
    return fetch(ident,user)


@app.post("/incidents/{ident}/precision")
def precision(ident:str,f:Retry,u=Depends(identity)):
    with db.write() as c:
        row=db.current(c,ident) if db.query(c,"select id from incidents where id=:i",i=ident) else None
        if not row or row["owner"]!=u["name"]:
            raise HTTPException(403,"Accès refusé")
        if (row["revision"]!=f.revision or row["status"]!="WAITING_APPROVAL" or not row["data"].get("question")
                or db.query(c,"select ticket from reviews where ticket=:t",t=row["data"].get("ticket"))):
            raise db.Conflict("Ce dossier a déjà évolué.")
        note=f.note.strip()
        if len(note)<3:
            raise db.Conflict("Précisez le symptôme.")
        db.archive(c,row)
        prompt=row["data"]["question"]
        desc=(row["description"]+" · "+note)
        db.query(c,"update incidents set revision=revision+1,status='QUEUED',description=:d,data=:p,updated=:t where id=:i",
                 i=ident,d=desc,p=db.dump({"motif_reanalyse":prompt+" · "+note}),t=db.now())
        db.record(c,u["name"],"Précision apportée",ident,note)
    return True


@app.post("/incidents/{ident}/decision")
def decide(ident:str,f:Decision,u=Depends(identity)):
    tech(ident,u)
    interventions.decide(ident,f.revision,f.ticket,f.choice,u["name"],f.note)
    return True


@app.post("/incidents/{ident}/assign")
def assign(ident:str,f:Revision | None=None,u=Depends(identity)):
    row = tech(ident,u)
    interventions.assign(ident,f.revision if f else row["revision"],u["name"])
    return True


@app.post("/incidents/{ident}/outcome")
def outcome(ident:str,f:Outcome,u=Depends(identity)):
    tech(ident,u)
    interventions.manual_result(ident,f.revision,u["name"],f.resolved,f.intervention,f.verification,f.cause_confirmee)
    return True


@app.post("/incidents/{ident}/recheck")
def recheck(ident:str,f:Revision,u=Depends(identity)):
    tech(ident,u)
    interventions.recheck(app.state.service,ident,f.revision,u["name"])
    return True


@app.post("/incidents/{ident}/reopen")
def reopen(ident:str,f:Retry,u=Depends(identity)):
    tech(ident,u)
    interventions.reopen(ident,f.revision,u["name"],f.note)
    return True


@app.post("/decisions/{ident}/{attempt}/{choice}")
def legacy_decision(ident:str,attempt:int,choice:Literal["approve","reject"],u=Depends(identity)):
    row = tech(ident,u)
    d = row["data"]
    if row["revision"] != 1 or attempt != d.get("tentative"):
        raise HTTPException(409,"Rechargez le dossier avant de décider.")
    interventions.decide(ident,1,d.get("ticket"),"auto" if choice=="approve" else "refuse",u["name"],
                         "" if choice=="approve" else "Refus depuis l’ancien client")
    return True


@app.get("/dashboard")
def dashboard(u=Depends(identity)):
    require(u,"ADMIN","TECHNICIAN")
    beat = db.run("select value from meta where name='monitor_time'")
    try:
        provider,model,key = providers.configuration()
    except ValueError:
        provider,model,key = "Configuration non reconnue","—",""
    return {"mesures":probes.metrics(),"monitoring":beat[0]["value"] if beat else "",
            "actif":db.settings()["actif"],"fournisseur":provider,"modele":model,"cle_configuree":bool(key)}


@app.get("/settings")
def get_settings(u=Depends(identity)):
    require(u,"ADMIN")
    return {**db.settings(), "sites_disponibles":allowed_sites()}


@app.post("/settings")
def configure(f:Settings,u=Depends(identity)):
    require(u,"ADMIN")
    with db.write() as c:
        cfg = {**db.DEFAULTS, **json.loads(db.query(c,"select data from settings where id=1")[0]["data"]),
               **f.model_dump(exclude_unset=True)}
        if cfg["site_suivi"] and cfg["site_suivi"] not in allowed_sites():
            raise HTTPException(422,"Choisissez un domaine configuré dans AIMS_DIAGNOSTIC_SITES.")
        db.query(c,"update settings set data=:d",d=db.dump(cfg))
        db.record(c,u["name"],"Paramètres de surveillance modifiés",
                  detail=f"CPU {f.cpu} %, RAM {f.ram} %, disque {f.disque} %. {f.consecutives} mesures espacées de {f.intervalle} s. "
                  f"Site suivi : {cfg['site_suivi'] or 'aucun'}. Spouleur : {'activé' if cfg['surveiller_spouleur'] else 'désactivé'}.")
    return True


@app.get("/audit")
def audit(u=Depends(identity), q:str=Query(default="",max_length=200), offset:int=Query(default=0,ge=0)):
    require(u,"ADMIN")
    return db.run("""select a.time,a.actor,a.event,a.detail,a.incident,i.kind,i.status,i.description
                     from audit a left join incidents i on i.id=a.incident
                     where a.event!='monitor' and (:q='' or instr(lower(coalesce(i.description,'')||' '||
                     coalesce(a.detail,'')||' '||a.event||' '||a.actor||' '||coalesce(a.incident,'')),lower(:q))>0)
                     order by a.rowid desc limit 100 offset :offset""",q=q,offset=offset)


@app.post("/demo/{what}")
def demo(what:Literal["cpu","service"],u=Depends(identity)):
    require(u,"TECHNICIAN","ADMIN")
    if what=="cpu":
        probes.launch_load()
    else:
        app.state.service.stop()
    db.audit(u["name"],"Test local",detail="Charge CPU témoin démarrée." if what=="cpu" else "Service HTTP témoin arrêté.")
    return True
