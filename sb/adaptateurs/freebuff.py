"""freebuff / Codebuff (checked on 2026-11-25, Windows).

Source: ~/.config/manicode/projects/<project>/chats/<timestamp>/: chat-meta.json (first message),
log.jsonl (process PID on the first line), run-state.json (working directory, read from the first KB).
NEVER reads credentials.json or device-key.json.
"""
import glob
import json
import os
import re

from .. import commun

session = commun.session
NOM = "freebuff"
FOURNISSEUR = "codebuff"
CAPACITES = {
    "etat_vivant": "yes: live PID from log.jsonl + end of turn 'Main prompt finished' in log.jsonl",
    "pid": "yes (log.jsonl), checked against the conversation start time",
    "transcript": "yes: chat-messages.json",
    "titre": "yes (first message, chat-meta.json)",
    "modele": "no",
    "fichiers_modifies": "not implemented",
    "fin_explicite": "no",
    "attente_validation": "not detected",
    "hooks": "no",
    "reprise": "freebuff (in the project folder)",
}


def racine():
    return commun.accueil() / ".config" / "manicode"


def detecter(procs):
    return {"installe": (racine() / "projects").exists(), "racine": str(racine()), "version": None,
            "processus": sum(1 for p in procs if "freebuff" in (p.get("nom") or "").lower())}


def _debut(chemin, n=8192):
    try:
        with open(chemin, encoding="utf-8", errors="replace") as f:
            return f.read(n)
    except OSError:
        return ""


def _tour_fini(log):
    """Last useful log message: 'Main prompt finished' = turn finished (checked on 2026-11-25)."""
    try:
        for l in reversed(commun.fin_fichier(log, 65536)):
            msg = (json.loads(l).get("msg") or "")
            if "Main prompt finished" in msg:
                return True
            if msg.startswith(("Start agent", "End agent", "Runtime")):
                return False
    except (OSError, ValueError):
        pass
    return False


def sessions(procs, depuis):
    par_pid = {p["pid"]: p for p in procs if "freebuff" in (p.get("nom") or "").lower()}
    res = []
    for d in glob.glob(str(racine() / "projects" / "*" / "chats" / "*")):
        mt = max(filter(None, (commun.mtime(os.path.join(d, f)) for f in ("chat-messages.json", "log.jsonl"))), default=None)
        if not mt or mt < depuis:
            continue
        meta = commun.lire_json(os.path.join(d, "chat-meta.json")) or {}
        m = re.search(r'"pid":\s*(\d+)', _debut(os.path.join(d, "log.jsonl"), 2048))
        pid = int(m.group(1)) if m else None
        m = re.search(r'"cwd":"((?:[^"\\]|\\.)*)"', _debut(os.path.join(d, "run-state.json")))
        cwd = json.loads(f'"{m.group(1)}"') if m else None
        p = par_pid.get(pid)
        nom = os.path.basename(d)  # e.g. 2026-11-25T14-57-14.490Z: start of the conversation
        debut = commun.depuis_iso(nom[:11] + nom[11:19].replace("-", ":") + "Z") if len(nom) >= 19 else None
        if p and debut and p.get("debut") and abs(p["debut"] - debut) > 600:
            p = None  # PID reused by another process
        if p:
            fini = _tour_fini(os.path.join(d, "log.jsonl"))
            statut, fiab = ("attente-reponse", "probable") if fini else ("en-cours", "probable")
            preuve = f"PID {pid} alive, " + ("log: 'Main prompt finished'" if fini else "turn in progress according to the log")
        else:
            statut, fiab, preuve = "arrete", "probable", f"PID {pid} not found"
        res.append(session(
            id_natif=os.path.basename(os.path.dirname(os.path.dirname(d))) + "/" + os.path.basename(d),
            agent=NOM, fournisseur=FOURNISSEUR, pid=pid if p else None, cwd=cwd,
            titre=commun.court(meta.get("firstPrompt"), 80), derniere_activite=mt, statut=statut, fiabilite=fiab,
            preuve=preuve, transcript=d, reprise="freebuff (in the project folder)"))
    return res
