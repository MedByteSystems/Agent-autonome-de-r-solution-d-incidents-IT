"""SQLite local. Les transitions et leur trace d'audit sont validées ensemble."""
import json
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env")
ROOT = Path(os.getenv("AIMS_DATA", BASE / "data")).resolve()
ROOT.mkdir(exist_ok=True, parents=True)
engine = create_engine("sqlite:///" + (ROOT / "aims.db").as_posix(), connect_args={"timeout": 20})
WORKING = ("QUEUED", "DIAGNOSING", "PLANNING", "WAITING_APPROVAL", "EXECUTING", "VERIFYING")
DEFAULTS = dict(cpu=80, ram=90, disque=95, intervalle=10, consecutives=3, actif=True,
                site_suivi="", intervalle_site=60, surveiller_spouleur=False)


class Conflict(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def dump(value):
    return json.dumps(value, ensure_ascii=False)


@contextmanager
def write():
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        yield connection


def query(connection, sql, **args):
    result = connection.execute(text(sql), args)
    if result.returns_rows:
        return [dict(row) for row in result.mappings()]
    return result.rowcount


def run(sql, **args):
    with engine.begin() as connection:
        return query(connection, sql, **args)


def record(c, actor, event, ident="", detail="", key=None):
    query(c, """insert or ignore into audit(time,actor,event,incident,detail,event_key)
                values(:t,:a,:e,:i,:d,:k)""",
          t=now(), a=actor, e=event, i=ident, d=detail, k=key)


def audit(actor, event, ident="", detail=""):
    with write() as c:
        record(c, actor, event, ident, detail)


def init():
    with engine.connect() as c:
        c.exec_driver_sql("pragma journal_mode=WAL")
    with write() as c:
        for sql in [
            "create table if not exists users(name text primary key, hash text, role text, active integer default 1)",
            "create table if not exists sessions(token text primary key, name text, expires real)",
            """create table if not exists incidents(id text primary key, owner text, kind text,
               description text, source text, status text, created text, data text default '{}')""",
            "create table if not exists audit(time text, actor text, event text, incident text)",
            "create table if not exists settings(id integer primary key, data text)",
            "create table if not exists meta(name text primary key, value text)",
            """create table if not exists reviews(ticket text primary key, incident text, revision integer,
               actor text, choice text, note text, at text)""",
            "create table if not exists executions(ticket text primary key, incident text, result text)",
            """create table if not exists archived_runs(incident text, revision integer, at text, status text,
               data text, primary key(incident,revision))""",
            "create index if not exists by_status_kind on incidents(status,kind)",
            "create index if not exists by_incident on audit(incident)",
        ]:
            query(c, sql)
        for table, fields in {
            "incidents": {"assignee": "text", "capteur": "text", "revision": "integer not null default 1", "updated": "text"},
            "audit": {"detail": "text default ''", "event_key": "text"},
        }.items():
            columns = {row["name"] for row in query(c, f"pragma table_info({table})")}
            for field, definition in fields.items():
                if field not in columns:
                    query(c, f"alter table {table} add column {field} {definition}")
        query(c, "create unique index if not exists audit_event_key on audit(event_key) where event_key is not null")
        query(c, "insert or ignore into settings values(1,:d)", d=dump(DEFAULTS))
        if not query(c, "select name from meta where name='workflow_v3'"):
            # Preserve old checkpoints on disk. Old authorisations never carry over to a new plan.
            for row in query(c, "select * from incidents where status in ('NEW','QUEUED','PLANNING','DIAGNOSING','WAITING_APPROVAL','EXECUTING','VERIFYING')"):
                archive(c, row)
                query(c, """update incidents set status='QUEUED',revision=revision+1,data='{}',
                             updated=:t where id=:i""", i=row["id"], t=now())
                record(c, "AIMS", "Reprise après mise à jour", row["id"],
                       "Ancien dossier conservé. Une nouvelle analyse et une nouvelle décision sont requises.")
            query(c, "drop index if exists one_monitor")
            query(c, "insert into meta values('workflow_v3','1')")


def create(owner, kind, desc, source, capteur=None):
    ident = uuid.uuid4().hex
    with write() as c:
        if source == "MONITOR":
            active = query(c, """select id from incidents where kind=:k and source='MONITOR'
                              and coalesce(capteur,kind)=:capteur
                              and status not in ('RESOLVED','ESCALATED','FAILED','REFUSED','UNRESOLVED') limit 1""", k=kind, capteur=capteur or kind)
            if active:
                return active[0]["id"]
        query(c, """insert into incidents(id,owner,kind,description,source,status,created,updated,capteur)
                    values(:i,:o,:k,:d,:s,'QUEUED',:t,:t,:capteur)""",
              i=ident, o=owner, k=kind, d=desc, s=source, t=now(), capteur=(capteur or kind) if source=="MONITOR" else None)
        record(c, owner, "Incident créé", ident, desc)
    return ident


def decode(row):
    row["data"] = json.loads(row["data"] or "{}")
    return row


def get(ident):
    return decode(run("select * from incidents where id=:i", i=ident)[0])


def current(c, ident):
    rows = query(c, "select * from incidents where id=:i", i=ident)
    if not rows:
        raise KeyError(ident)
    return decode(rows[0])


def archive(c, row):
    payload = row["data"] if isinstance(row["data"], str) else dump(row["data"])
    query(c, "insert or ignore into archived_runs values(:i,:r,:t,:s,:d)",
          i=row["id"], r=row["revision"], t=now(), s=row["status"], d=payload)


def save(ident, revision, status, data, event, detail, key):
    with write() as c:
        count = query(c, """update incidents set status=:s,data=:d,updated=:t
                             where id=:i and revision=:r""",
                      s=status, d=dump(data), t=now(), i=ident, r=revision)
        if count != 1:
            raise Conflict("Cette analyse a été remplacée.")
        record(c, "AIMS", event, ident, detail, f"{ident}:{revision}:{key}")


def history(ident):
    return run("select time,actor,event,detail from audit where incident=:i order by rowid", i=ident)


def settings():
    return {**DEFAULTS, **json.loads(run("select data from settings where id=1")[0]["data"])}
