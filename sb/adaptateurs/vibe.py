"""Mistral Vibe (vérifié : vibe 3.1.4, Windows).

Sources : ~/.vibe/logs/session/unified/<id>/meta.json (début, fin, répertoire, branche, modèle)
et ~/.vibe/logs/session/active/.registry (sessions ouvertes selon Vibe).
Les données restent lisibles après la fin de l'abonnement : rien n'est stocké chez Mistral par l'adaptateur.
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
    "etat_vivant": "oui : verrou active/<id>.lock.json (PID) + dernier enregistrement du journal (receipt_succeeded = tour fini)",
    "pid": "oui (process_id du verrou, vérifié par l'heure de démarrage)",
    "transcript": "oui : logs/session/unified/<id>/ (journal, chunks)",
    "titre": "oui si renseigné (meta.title)",
    "modele": "oui (meta.config.active_model)",
    "fichiers_modifies": "non implémenté",
    "fin_explicite": "partiel : disparition du verrou (fin normale ou non, indistinctes)",
    "hooks": "oui : hooks.toml (pre_tool utilisé pour la garde forge) ; autres types à vérifier",
    "attente_validation": "non détectée",
    "reprise": "vibe --continue / reprise par session (pointeurs continue-pointers)",
}


def racine():
    return commun.accueil() / ".vibe"


def _est_proc(p):
    return (p.get("nom") or "").lower() in ("vibe", "vibe.exe", "vibe-app-server.exe", "vibe-acp.exe", "vibe-app-server", "vibe-acp")


def detecter(procs):
    return {"installe": racine().exists(), "racine": str(racine()), "version": None,
            "processus": sum(1 for p in procs if _est_proc(p))}


def _actives():
    """{session_id: verrou} d'après logs/session/active/<id>.lock.json (vérifié sur vibe 3.1.4)."""
    res = {}
    for f in glob.glob(str(racine() / "logs" / "session" / "active" / "*.lock.json")):
        v = commun.lire_json(f) or {}
        if v.get("session_id"):
            res[v["session_id"]] = v
    return res


def _dernier_type(d):
    """Type du dernier enregistrement du journal ; « receipt_succeeded » = tour terminé."""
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
            p = None  # PID réutilisé
        if verrou and p:
            dernier = _dernier_type(d)
            age = commun.maintenant() - (mt or 0)
            if dernier == "receipt_succeeded":
                statut, fiab = "attente-reponse", "probable"
            elif age < 300:
                statut, fiab = "en-cours", "probable"
            else:
                statut, fiab = "inconnu", "supposition"
            preuve = f"verrou actif (PID {p['pid']} vivant), dernier enregistrement du journal : {dernier}, il y a {int(age // 60)} min"
        elif verrou:
            statut, fiab, preuve = "interrompu", "probable", f"verrou présent mais PID {verrou.get('process_id')} absent"
        else:
            statut, fiab, preuve = "arrete", "probable", "aucun verrou actif"
        env = meta.get("environment") or {}
        res.append(session(
            id_natif=sid, agent=NOM, fournisseur=FOURNISSEUR, modele=(meta.get("config") or {}).get("active_model"),
            pid=p["pid"] if p else None, processus_debut=p.get("debut") if p else None,
            cwd=env.get("working_directory") or meta.get("origin_directory"), titre=meta.get("title"),
            debut=commun.depuis_iso(meta.get("start_time")), derniere_activite=mt, statut=statut,
            fiabilite=fiab, preuve=preuve, transcript=d, reprise="vibe (reprise de session)",
            branche_declaree=meta.get("git_branch")))
    return res
