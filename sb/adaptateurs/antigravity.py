"""Antigravity CLI "agy" (checked on 2026-11-25, Windows).

Source: ~/.gemini/antigravity-cli/conversation_summaries.db (read-only): CASCADE_RUN_STATUS_* status,
working folders (workspace_uris), last input. The presence/*.lock files stay after closing:
they prove nothing on their own, so a process is required too.
"""
import json
import sqlite3
import urllib.parse

from .. import commun

session = commun.session
NOM = "antigravity-cli"
FOURNISSEUR = "google"
CAPACITES = {
    "etat_vivant": "partial: CASCADE_RUN_STATUS_* status (RUNNING / IDLE) + process presence",
    "pid": "process only",
    "transcript": "yes: conversations/<id>.db",
    "titre": "yes if set (title)",
    "modele": "no",
    "fichiers_modifies": "not implemented",
    "fin_explicite": "no (killed status for a forced stop)",
    "attente_validation": "not detected",
    "hooks": "to be checked",
    "reprise": "agy (resume conversation)",
}


def racine():
    return commun.accueil() / ".gemini" / "antigravity-cli"


def _est_proc(p):
    # executable name only: other command lines may mention "antigravity"
    return (p.get("nom") or "").lower() in ("agy", "agy.exe")


def detecter(procs):
    return {"installe": (racine() / "conversation_summaries.db").exists(), "racine": str(racine()), "version": None,
            "processus": sum(1 for p in procs if _est_proc(p))}


def _chemin(uri):
    if not uri.startswith("file:///"):
        return uri
    p = urllib.parse.unquote(uri[8:])
    return p if len(p) > 1 and p[1] == ":" else "/" + p


def sessions(procs, depuis):
    db = racine() / "conversation_summaries.db"
    if not db.exists():
        return []
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        lignes = c.execute("select conversation_id, title, preview, status, killed, last_modified_time, workspace_uris "
                           "from conversation_summaries where coalesce(parent_conversation_id, '') = ''").fetchall()
        c.close()
    except sqlite3.Error:
        return []
    vivants = [p for p in procs if _est_proc(p)]
    depart = min((p.get("debut") or 0 for p in vivants), default=None)
    res = []
    for cid, titre, apercu, statut_agy, tue, maj, uris in lignes:
        mt = commun.depuis_iso((maj or "").replace(" ", "T")[:26] + "+00:00") if maj else None
        if not mt or mt < depuis:
            continue
        try:
            cwd = _chemin((json.loads(uris or "[]") or [""])[0])
        except ValueError:
            cwd = None
        etat = (statut_agy or "").replace("CASCADE_RUN_STATUS_", "").lower()
        # a process does not say which conversation it holds: only one active since the process started is linked to it
        ouverte = depart is not None and mt >= depart - 60
        if tue:
            statut, fiab = "interrompu", "certain"
        elif ouverte and etat == "running":
            statut, fiab = "en-cours", "probable"
        elif ouverte:
            statut, fiab = "attente-reponse", "probable"
        else:
            statut, fiab = "arrete", "probable"
        res.append(session(
            id_natif=cid, agent=NOM, fournisseur=FOURNISSEUR, cwd=cwd, titre=titre or commun.court(apercu, 80),
            derniere_activite=mt, statut=statut, fiabilite=fiab,
            preuve=f"status {statut_agy}" + (", active since agy started" if ouverte else ", no activity since an agy process started"),
            transcript=str(racine() / "conversations" / f"{cid}.db"), reprise="agy (resume conversation)"))
    return res
