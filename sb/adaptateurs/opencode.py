"""opencode (vérifié le 2026-11-25, PC Windows).

Source : ~/.local/share/opencode/opencode.db, table session_v2 (lecture seule).
Ne lit JAMAIS les tables account, control_account, credential (jetons).
"""
import json
import os
import sqlite3

from .. import commun

session = commun.session
NOM = "opencode"
FOURNISSEUR = "variable"
CAPACITES = {
    "etat_vivant": "oui : time_busy / time_idle / idle_outcome de session_v2, plus présence du processus",
    "pid": "processus seulement (un processus peut servir plusieurs sessions)",
    "transcript": "oui : opencode.db (messages, parts)",
    "titre": "oui (session_v2.title)",
    "modele": "oui (session_v2.model : fournisseur et modèle)",
    "fichiers_modifies": "non implémenté",
    "fin_explicite": "non",
    "attente_validation": "non détectée",
    "hooks": "plugins opencode (non utilisés)",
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
    # un processus ne dit pas quelle session il tient : seule une session active depuis son démarrage lui est rattachée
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
            statut, fiab, preuve = "en-cours", "probable", "time_busy postérieur à time_idle, session active depuis le démarrage du processus"
        elif ouverte and issue == "failed":
            statut, fiab, preuve = "interrompu", "probable", "dernier tour en échec (idle_outcome=failed)"
        elif ouverte:
            statut, fiab, preuve = "attente-reponse", "probable", f"tour terminé ({issue}), session active depuis le démarrage du processus"
        else:
            statut, fiab, preuve = "arrete", "probable", f"pas d'activité depuis le démarrage d'un processus opencode ; dernier tour : {issue}"
        res.append(session(
            id_natif=sid, agent=NOM, fournisseur=m.get("providerID") or FOURNISSEUR, modele=m.get("id"),
            cwd=cwd, titre=titre, debut=(cree or 0) / 1000, derniere_activite=(maj or 0) / 1000,
            statut=statut, fiabilite=fiab, preuve=preuve, transcript=str(db), reprise=f"opencode --session {sid}"))
    return res
