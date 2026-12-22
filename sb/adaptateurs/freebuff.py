"""freebuff / Codebuff (vérifié le 2026-11-25, PC Windows).

Source : ~/.config/manicode/projects/<projet>/chats/<horodatage>/ : chat-meta.json (premier message),
log.jsonl (PID du processus en 1re ligne), run-state.json (répertoire de travail, lu sur les premiers Ko).
Ne lit JAMAIS credentials.json ni device-key.json.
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
    "etat_vivant": "oui : PID de log.jsonl vivant + fin de tour « Main prompt finished » dans log.jsonl",
    "pid": "oui (log.jsonl), vérifié par l'heure de début de la conversation",
    "transcript": "oui : chat-messages.json",
    "titre": "oui (premier message, chat-meta.json)",
    "modele": "non",
    "fichiers_modifies": "non implémenté",
    "fin_explicite": "non",
    "attente_validation": "non détectée",
    "hooks": "non",
    "reprise": "freebuff (dans le dossier du projet)",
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
    """Dernier message utile du journal : « Main prompt finished » = tour terminé (vérifié le 2026-11-25)."""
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
        nom = os.path.basename(d)  # ex. 2026-11-25T14-57-14.490Z : début de la conversation
        debut = commun.depuis_iso(nom[:11] + nom[11:19].replace("-", ":") + "Z") if len(nom) >= 19 else None
        if p and debut and p.get("debut") and abs(p["debut"] - debut) > 600:
            p = None  # PID réutilisé par un autre processus
        if p:
            fini = _tour_fini(os.path.join(d, "log.jsonl"))
            statut, fiab = ("attente-reponse", "probable") if fini else ("en-cours", "probable")
            preuve = f"PID {pid} vivant, " + ("journal : « Main prompt finished »" if fini else "tour en cours d'après le journal")
        else:
            statut, fiab, preuve = "arrete", "probable", f"PID {pid} absent"
        res.append(session(
            id_natif=os.path.basename(os.path.dirname(os.path.dirname(d))) + "/" + os.path.basename(d),
            agent=NOM, fournisseur=FOURNISSEUR, pid=pid if p else None, cwd=cwd,
            titre=commun.court(meta.get("firstPrompt"), 80), derniere_activite=mt, statut=statut, fiabilite=fiab,
            preuve=preuve, transcript=d, reprise="freebuff (dans le dossier du projet)"))
    return res
