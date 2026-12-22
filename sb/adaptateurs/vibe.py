"""Mistral Vibe (checked: vibe 3.1.4, Windows).

Sources: ~/.vibe/logs/session/unified/<id>/meta.json (start, end, directory, branch, model)
and ~/.vibe/logs/session/active/<id>.lock.json (sessions Vibe considers open).
The data stays readable after a subscription ends: the adapter stores nothing at Mistral.
"""
import glob
import json
import os
import re

from .. import commun
session = commun.session

NOM = "mistral-vibe"
FOURNISSEUR = "mistral"
CAPACITES = {
    "etat_vivant": "yes: active/<id>.lock.json lock (PID) + last journal record (receipt_succeeded = turn finished)",
    "pid": "yes (process_id from the lock, checked against the start time)",
    "transcript": "yes: logs/session/unified/<id>/ (journal, chunks)",
    "titre": "yes if set (meta.title)",
    "modele": "yes (meta.config.active_model)",
    "fichiers_modifies": "not implemented",
    "fin_explicite": "partial: the lock disappears (normal and abnormal ends look the same)",
    "hooks": "yes: hooks.toml (pre_tool); other types to be checked",
    "attente_validation": "not detected",
    "reprise": "vibe --continue / resume by session (continue-pointers)",
}


def racine():
    return commun.accueil() / ".vibe"


def _est_proc(p):
    return (p.get("nom") or "").lower() in ("vibe", "vibe.exe", "vibe-app-server.exe", "vibe-acp.exe", "vibe-app-server", "vibe-acp")


def detecter(procs):
    return {"installe": racine().exists(), "racine": str(racine()), "version": None,
            "processus": sum(1 for p in procs if _est_proc(p))}


def _actives():
    """{session_id: lock} from logs/session/active/<id>.lock.json (checked on vibe 3.1.4)."""
    res = {}
    for f in glob.glob(str(racine() / "logs" / "session" / "active" / "*.lock.json")):
        v = commun.lire_json(f) or {}
        if v.get("session_id"):
            res[v["session_id"]] = v
    return res


def _dernier_type(d):
    """Type of the last journal record; "receipt_succeeded" = turn finished."""
    for j in sorted(glob.glob(os.path.join(d, "journal", "*.jsonl")), reverse=True):
        for l in reversed(commun.fin_fichier(j, 65536)):
            try:
                return json.loads(l).get("type")
            except ValueError:
                continue
    return None


def sessions(procs, depuis):
    actives = _actives()
    par_pid = {p["pid"]: p for p in procs}
    res = []
    for d in glob.glob(str(racine() / "logs" / "session" / "unified" / "*")):
        meta = commun.lire_json(os.path.join(d, "meta.json"))
        if not meta:
            continue
        journaux = glob.glob(os.path.join(d, "journal", "*")) + [os.path.join(d, "meta.json")]
        mt = max(filter(None, map(commun.mtime, journaux)), default=None)
        sid = meta.get("session_id") or os.path.basename(d)
        verrou = actives.get(sid)
        if not verrou and (not mt or mt < depuis):
            continue
        p = par_pid.get(verrou.get("process_id")) if verrou else None
        acquis = commun.depuis_iso(verrou.get("acquired_at")) if verrou else None
        if p and acquis and p.get("debut") and abs(p["debut"] - acquis) > 600:
            p = None  # PID reused
        if verrou and p:
            dernier = _dernier_type(d)
            age = commun.maintenant() - (mt or 0)
            if dernier == "receipt_succeeded":
                statut, fiab = "attente-reponse", "probable"
            elif age < 300:
                statut, fiab = "en-cours", "probable"
            else:
                statut, fiab = "inconnu", "supposition"
            preuve = f"active lock (PID {p['pid']} alive), last journal record: {dernier}, {int(age // 60)} min ago"
        elif verrou:
            statut, fiab, preuve = "interrompu", "probable", f"lock present but PID {verrou.get('process_id')} not found"
        else:
            statut, fiab, preuve = "arrete", "probable", "no active lock"
        env = meta.get("environment") or {}
        res.append(session(
            id_natif=sid, agent=NOM, fournisseur=FOURNISSEUR, modele=(meta.get("config") or {}).get("active_model"),
            pid=p["pid"] if p else None, processus_debut=p.get("debut") if p else None,
            cwd=env.get("working_directory") or meta.get("origin_directory"), titre=meta.get("title"),
            debut=commun.depuis_iso(meta.get("start_time")), derniere_activite=mt, statut=statut,
            fiabilite=fiab, preuve=preuve, transcript=d, reprise="vibe (resume session)",
            branche_declaree=meta.get("git_branch")))
    return res
