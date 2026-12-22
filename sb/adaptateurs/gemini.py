"""Gemini CLI (binary not in PATH on 2026-11-25; history present in ~/.gemini/tmp).

Sources: ~/.gemini/tmp/<project>/chats/session-*.jsonl (first line: sessionId, startTime, lastUpdated)
and ~/.gemini/projects.json (path -> project name). No live state is published.
"""
import glob
import os
import re

from .. import commun
session = commun.session

NOM = "gemini-cli"
FOURNISSEUR = "google"
CAPACITES = {
    "etat_vivant": "no: only the presence of a node ... gemini process",
    "pid": "process only, cannot be linked to a chat file",
    "transcript": "yes: tmp/<project>/chats/session-*.jsonl",
    "titre": "no",
    "modele": "not checked",
    "fichiers_modifies": "not implemented",
    "fin_explicite": "no",
    "hooks": "to be checked with an installed binary (not in PATH)",
    "reprise": "gemini --resume (to be checked)",
}


def racine():
    return commun.accueil() / ".gemini"


def _est_proc(p):
    return bool(re.search(r"gemini(-cli)?[/\\ ]|[/\\]gemini(\.exe|\.cmd)?\b", p.get("cmd") or "")) and "antigravity" not in (p.get("cmd") or "").lower()


def detecter(procs):
    return {"installe": (racine() / "tmp").exists(), "racine": str(racine()), "version": None,
            "remarques": "gemini binary not found in PATH", "processus": sum(1 for p in procs if _est_proc(p))}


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
            preuve=("gemini process present, cannot be linked" if vivant else "no gemini process")
            + ("; file modified less than 15 min ago" if recent else ""),
            transcript=f))
    return res
