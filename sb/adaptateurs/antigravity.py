"""Antigravity CLI « agy » (vérifié le 2026-11-25, PC Windows).

Source : ~/.gemini/antigravity-cli/conversation_summaries.db (lecture seule) : statut CASCADE_RUN_STATUS_*,
dossiers de travail (workspace_uris), dernière saisie. Les verrous presence/*.lock restent après fermeture :
ils ne prouvent rien seuls, on exige aussi un processus.
"""
import json
import sqlite3
import urllib.parse

from .. import commun

session = commun.session
NOM = "antigravity-cli"
FOURNISSEUR = "google"
CAPACITES = {
    "etat_vivant": "partiel : statut CASCADE_RUN_STATUS_* (RUNNING / IDLE) + présence du processus",
    "pid": "processus seulement",
    "transcript": "oui : conversations/<id>.db",
    "titre": "oui si renseigné (title)",
    "modele": "non",
    "fichiers_modifies": "non implémenté",
    "fin_explicite": "non (statut killed pour un arrêt forcé)",
    "attente_validation": "non détectée",
    "hooks": "à vérifier",
    "reprise": "agy (reprise de conversation)",
}


def racine():
    return commun.accueil() / ".gemini" / "antigravity-cli"


def _est_proc(p):
    # nom de l'exécutable seulement : d'autres lignes de commande peuvent citer « antigravity »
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
        # un processus ne dit pas quelle conversation il tient : seule une conversation active depuis son démarrage lui est rattachée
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
            preuve=f"statut {statut_agy}" + (", active depuis le démarrage d'agy" if ouverte else ", pas d'activité depuis le démarrage d'un processus agy"),
            transcript=str(racine() / "conversations" / f"{cid}.db"), reprise="agy (reprise de conversation)"))
    return res
