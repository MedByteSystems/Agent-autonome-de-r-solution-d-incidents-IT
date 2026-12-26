"""Décisions du technicien. Le contrôle du rôle et du dossier se fait aussi dans la transaction."""
import db
from diagnostic import ACTION_NAMES
from workflow import measure, verify_action


def check_owner(c, row, actor, revision):
    user = db.query(c, "select role,active from users where name=:a", a=actor)
    if not user or not user[0]["active"] or user[0]["role"] != "TECHNICIAN":
        raise db.Conflict("Le compte technicien a changé. Reconnectez-vous.")
    if row["revision"] != revision:
        raise db.Conflict("Le dossier a changé. Actualisez la page.")
    if row.get("assignee") and row["assignee"] != actor:
        raise db.Conflict("Un autre technicien a pris en charge ce dossier.")


def decide(ident, revision, ticket, choice, actor, note):
    with db.write() as c:
        row = db.current(c, ident)
        check_owner(c, row, actor, revision)
        d = row["data"]
        if row["status"] != "WAITING_APPROVAL" or d.get("ticket") != ticket:
            raise db.Conflict("La décision affichée a expiré.")
        if choice == "auto" and d.get("option", {}).get("action", "EXAMEN") not in set(ACTION_NAMES) - {"EXAMEN"}:
            raise db.Conflict("Aucune action automatique autorisée pour ce dossier.")
        note = note.strip()
        if choice == "refuse" and len(note) < 3:
            raise db.Conflict("Précisez le motif du refus.")
        if not db.query(c, "insert or ignore into reviews values(:t,:i,:r,:a,:c,:n,:d)", t=ticket,
                        i=ident,r=revision,a=actor,c=choice,n=note,d=db.now()):
            raise db.Conflict("Une décision a déjà été enregistrée pour cette tentative.")
        db.query(c, "update incidents set assignee=:a,updated=:t where id=:i", a=actor,i=ident,t=db.now())
        label = {"auto":"Correction automatique approuvée","manual":"Mode manuel choisi","refuse":"Refus du technicien"}[choice]
        detail = (ACTION_NAMES[d["option"]["action"]] if choice == "auto" else "") + (" · " + note if note else "")
        db.record(c, actor, label, ident, detail.strip(" ·"))


def assign(ident, revision, actor):
    with db.write() as c:
        row = db.current(c, ident)
        check_owner(c, row, actor, revision)
        if row["status"] not in {"ESCALATED", "UNRESOLVED", "FAILED"}:
            raise db.Conflict("Le dossier n’est pas en attente de prise en charge.")
        db.query(c, "update incidents set status='MANUAL_IN_PROGRESS',assignee=:a,updated=:t where id=:i",
                 a=actor,i=ident,t=db.now())
        db.record(c, actor, "Intervention manuelle ouverte", ident, "Dossier pris en charge.")


def manual_result(ident, revision, actor, resolved, intervention, verification, cause_confirmee=""):
    intervention, verification = intervention.strip(), verification.strip()
    if min(len(intervention), len(verification)) < 3:
        raise db.Conflict("Renseignez l’intervention réalisée et le résultat du contrôle.")
    with db.write() as c:
        row = db.current(c, ident)
        check_owner(c, row, actor, revision)
        if row["status"] != "MANUAL_IN_PROGRESS" or row["assignee"] != actor:
            raise db.Conflict("Ce dossier doit être en cours d’intervention par vous.")
        data = row["data"]
        cycle = (data.get("cycles") or [{}])[-1]
        assisted = data.get("confirmation_utilisateur_requise") and cycle.get("execution",{}).get("effectue")
        if assisted:
            intervention = cycle["execution"]["texte"] + " " + intervention
        result = {"mode":"automatique puis vérifiée par le technicien" if assisted else "manuelle", "resultat":"résolu" if resolved else "non résolu", "acteur":actor,
                  "date":db.now(), "intervention":intervention, "controle":verification,
                  "cause_confirmee":cause_confirmee.strip()}
        data["resolution"] = result
        data.setdefault("interventions", []).append(result)
        db.query(c, "update incidents set data=:d,status=:s,updated=:t where id=:i",
                 d=db.dump(data), s="RESOLVED" if resolved else "UNRESOLVED",t=result["date"],i=ident)
        db.record(c, actor, "Résolution confirmée par le technicien" if resolved else "Intervention sans résolution",
                  ident, f"{intervention} · Contrôle consigné : {verification}")


def recheck(service, ident, revision, actor):
    original = db.get(ident)
    if (original["status"] != "MANUAL_IN_PROGRESS" or original["assignee"] != actor
            or original["revision"] != revision):
        raise db.Conflict("Ce dossier doit être en cours d’intervention par vous.")
    data = original["data"]
    sig = data.get("signature") or {}
    only = {sig["agent"]} if sig.get("agent") else None
    after = measure(original, service, only)
    option = data.get("option", {})
    if sig.get("code") == "hosts_loopback":
        option = {"action":"RESTORE_TEST_HOST","cible":sig["cible"]}
    if option.get("action", "EXAMEN") != "EXAMEN":
        ok, detail = verify_action(option, data.get("indices", {}), after)
    else:
        ok, detail = None, "Nouveau relevé disponible. Le technicien doit vérifier le symptôme signalé."
    control = {"apres":after, "critere_satisfait":ok, "detail":detail, "date":db.now()}
    with db.write() as c:
        row = db.current(c, ident)
        check_owner(c, row, actor, revision)
        if row["status"] != "MANUAL_IN_PROGRESS" or row["assignee"] != actor:
            raise db.Conflict("L’état du dossier a changé pendant le contrôle.")
        row["data"]["controle_manuel"] = control
        db.query(c, "update incidents set data=:d,updated=:t where id=:i", d=db.dump(row["data"]),t=db.now(),i=ident)
        db.record(c, actor, "Mesures de contrôle après intervention", ident, detail)


def reopen(ident, revision, actor, note):
    if len(note.strip()) < 3:
        raise db.Conflict("Indiquez la raison de la nouvelle analyse.")
    with db.write() as c:
        row = db.current(c, ident)
        check_owner(c, row, actor, revision)
        if row["status"] not in {"UNRESOLVED","ESCALATED","FAILED","REFUSED","MANUAL_IN_PROGRESS","RESOLVED"}:
            raise db.Conflict("Une analyse ou une décision est déjà en cours.")
        db.archive(c, row)
        next_data = {"motif_reanalyse": note.strip()}
        last = row["data"].get("resolution")
        if last:
            next_data["derniere_intervention"] = last
        db.query(c, """update incidents set status='QUEUED',revision=revision+1,data=:d,updated=:t,
                       assignee=:a where id=:i""",i=ident,d=db.dump(next_data),t=db.now(),a=actor)
        db.record(c, actor, "Nouvelle analyse demandée", ident, note.strip())
