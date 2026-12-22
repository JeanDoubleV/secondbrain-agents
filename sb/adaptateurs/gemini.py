"""Gemini CLI (binaire absent du PATH le 2026-11-25 ; historique présent dans ~/.gemini/tmp).

Sources : ~/.gemini/tmp/<projet>/chats/session-*.jsonl (1re ligne : sessionId, startTime, lastUpdated)
et ~/.gemini/projects.json (chemin -> nom de projet). Aucun état vivant publié.
"""
import glob
import os
import re

from .. import commun
session = commun.session

NOM = "gemini-cli"
FOURNISSEUR = "google"
CAPACITES = {
    "etat_vivant": "non : seulement la présence d'un processus node … gemini",
    "pid": "processus seulement, non rattachable à un fichier de chat",
    "transcript": "oui : tmp/<projet>/chats/session-*.jsonl",
    "titre": "non",
    "modele": "non vérifié",
    "fichiers_modifies": "non implémenté",
    "fin_explicite": "non",
    "hooks": "à vérifier sur un binaire installé (absent du PATH)",
    "reprise": "gemini --resume (à vérifier)",
}


def racine():
    return commun.accueil() / ".gemini"


def _est_proc(p):
    return bool(re.search(r"gemini(-cli)?[/\\ ]|[/\\]gemini(\.exe|\.cmd)?\b", p.get("cmd") or "")) and "antigravity" not in (p.get("cmd") or "").lower()


def detecter(procs):
    return {"installe": (racine() / "tmp").exists(), "racine": str(racine()), "version": None,
            "remarques": "binaire gemini non trouvé dans le PATH", "processus": sum(1 for p in procs if _est_proc(p))}


def sessions(procs, depuis):
    projets = {v: k for k, v in ((commun.lire_json(racine() / "projects.json") or {}).get("projects") or {}).items()}
    vivant = any(_est_proc(p) for p in procs)
    res = []
    for f in glob.glob(str(racine() / "tmp" / "*" / "chats" / "session-*.jsonl")):
        mt = commun.mtime(f)
        if not mt or mt < depuis:
            continue
        meta = commun.premiere_ligne_json(f)
        dossier = os.path.basename(os.path.dirname(os.path.dirname(f)))
        cwd = projets.get(dossier)
        if not cwd:
            try:
                cwd = open(os.path.join(os.path.dirname(os.path.dirname(f)), ".project_root"), encoding="utf-8").read().strip()
            except OSError:
                cwd = None
        recent = commun.maintenant() - mt < 900
        res.append(session(
            id_natif=meta.get("sessionId") or os.path.basename(f), agent=NOM, fournisseur=FOURNISSEUR,
            cwd=cwd, debut=commun.depuis_iso(meta.get("startTime")), derniere_activite=mt,
            statut="inconnu" if vivant else "arrete", fiabilite="supposition" if vivant else "probable",
            preuve=("processus gemini présent, non rattachable" if vivant else "aucun processus gemini")
            + (" ; fichier modifié il y a moins de 15 min" if recent else ""),
            transcript=f))
    return res
