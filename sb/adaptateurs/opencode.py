"""opencode (checked on 2026-11-25, Windows).

Source: ~/.local/share/opencode/opencode.db, session_v2 table (read-only).
NEVER reads the account, control_account or credential tables (tokens).
"""
import json
import os
import sqlite3

from .. import commun

session = commun.session
NOM = "opencode"
FOURNISSEUR = "variable"
CAPACITES = {
    "etat_vivant": "yes: time_busy / time_idle / idle_outcome from session_v2, plus process presence",
    "pid": "process only (one process can serve several sessions)",
    "transcript": "yes: opencode.db (messages, parts)",
    "titre": "yes (session_v2.title)",
    "modele": "yes (session_v2.model: provider and model)",
    "fichiers_modifies": "not implemented",
    "fin_explicite": "no",
    "attente_validation": "not detected",
    "hooks": "opencode plugins (not used)",
    "reprise": "opencode --session <id>",
}


def racine():
    return commun.accueil() / ".local" / "share" / "opencode"


def _est_proc(p):
    return (p.get("nom") or "").lower() in ("opencode", "opencode.exe")


def detecter(procs):
    return {"installe": (racine() / "opencode.db").exists(), "racine": str(racine()), "version": None,
            "processus": sum(1 for p in procs if _est_proc(p))}


def sessions(procs, depuis):
    db = racine() / "opencode.db"
    if not db.exists():
        return []
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        lignes = c.execute("select id, title, directory, model, agent, time_created, time_updated, time_busy, time_idle, "
                           "idle_outcome from session_v2 where parent_id is null and time_archived is null and time_updated >= ?",
                           (int(depuis * 1000),)).fetchall()
        c.close()
    except sqlite3.Error:
        return []
    vivant = [p for p in procs if _est_proc(p)]
    # a process does not say which session it holds: only one active since the process started is linked to it
    depart = min((p.get("debut") or 0 for p in vivant), default=None)
    res = []
    for sid, titre, cwd, modele, agent, cree, maj, busy, idle, issue in lignes:
        try:
            m = json.loads(modele or "{}")
        except ValueError:
            m = {}
        ouverte = depart is not None and (maj or 0) / 1000 >= depart - 60
        occupe = busy and (not idle or busy > idle)
        if ouverte and occupe:
            statut, fiab, preuve = "en-cours", "probable", "time_busy later than time_idle, session active since the process started"
        elif ouverte and issue == "failed":
            statut, fiab, preuve = "interrompu", "probable", "last turn failed (idle_outcome=failed)"
        elif ouverte:
            statut, fiab, preuve = "attente-reponse", "probable", f"turn finished ({issue}), session active since the process started"
        else:
            statut, fiab, preuve = "arrete", "probable", f"no activity since an opencode process started; last turn: {issue}"
        res.append(session(
            id_natif=sid, agent=NOM, fournisseur=m.get("providerID") or FOURNISSEUR, modele=m.get("id"),
            cwd=cwd, titre=titre, debut=(cree or 0) / 1000, derniere_activite=(maj or 0) / 1000,
            statut=statut, fiabilite=fiab, preuve=preuve, transcript=str(db), reprise=f"opencode --session {sid}"))
    return res
