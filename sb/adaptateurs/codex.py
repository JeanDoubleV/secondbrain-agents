"""Codex (vérifié : codex-cli 0.172.0 et application Codex Desktop, Windows).

Sources : ~/.codex/state_5.sqlite (table threads, lecture seule) et le rollout JSONL de chaque fil
(événements task_started / task_complete / turn_aborted, appels apply_patch).
L'application de bureau sert tous les fils par un seul app-server : un PID ne désigne pas un fil.
"""
import glob
import json
import os
import re
import sqlite3

from .. import commun
session = commun.session

NOM = "codex"
FOURNISSEUR = "openai"
CAPACITES = {
    "etat_vivant": "partiel : dernier événement du rollout (tour lancé, terminé, interrompu) + accusés de lecture",
    "pid": "non par fil (app-server partagé) ; présence du processus seulement",
    "transcript": "oui : sessions/AAAA/MM/JJ/rollout-*.jsonl",
    "titre": "oui (threads.title)",
    "modele": "oui (threads.model)",
    "fichiers_modifies": "partiel : apply_patch seulement ; absent des rollouts Codex Desktop observés (2026-11-25)",
    "fin_explicite": "non (fil toujours réouvrable)",
    "hooks": "notify (fin de tour) dans config.toml ; déjà utilisé par l'application",
    "attente_validation": "non détectée (pas d'événement fiable identifié)",
    "reprise": "codex resume <id>",
}
_FICHIER = re.compile(r"\*\*\* (?:Update|Add|Delete) File: ([^\n]+)")


def _chaines(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from _chaines(v)
    elif isinstance(o, list):
        for v in o:
            yield from _chaines(v)


def racine():
    return os.environ.get("CODEX_HOME") or str(commun.accueil() / ".codex")


def _est_proc(p):
    return (p.get("nom") or "").lower() in ("codex", "codex.exe")


def detecter(procs):
    r = racine()
    return {"installe": os.path.isdir(r), "racine": r, "version": _version(r),
            "processus": sum(1 for p in procs if _est_proc(p))}


def _version(r):
    f = sorted(glob.glob(os.path.join(r, "sessions", "*", "*", "*", "*.jsonl")), key=os.path.getmtime)
    return (commun.premiere_ligne_json(f[-1]).get("payload") or {}).get("cli_version") if f else None


def _fils(r, depuis):
    db = os.path.join(r, "state_5.sqlite")
    if not os.path.exists(db):
        return []
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        c.row_factory = sqlite3.Row
        lignes = [dict(x) for x in c.execute("select * from threads where updated_at >= ? and coalesce(archived,0)=0", (int(depuis),))]
        try:  # accusés de lecture : un résultat non lu attend vraiment the user
            nonlus = {r[0] for r in c.execute("select thread_id from thread_read_receipts where first_unread_turn is not null")}
        except sqlite3.Error:
            nonlus = set()
        for x in lignes:
            x["_non_lu"] = x["id"] in nonlus
        c.close()
        return lignes
    except sqlite3.Error:
        return []


def _rollout(chemin):
    info = {"fichiers": set()}
    meta = commun.premiere_ligne_json(chemin).get("payload") or {}
    racines = [x for x in meta.get("runtime_workspace_roots") or [] if ".codex" not in x]
    info["cwd"] = racines[0] if racines else meta.get("cwd")
    try:
        with open(chemin, encoding="utf-8", errors="replace") as f:
            for l in f:
                if "File: " in l:  # chemins échappés dans le JSON : chercher dans les chaînes décodées
                    try:
                        for texte in _chaines(json.loads(l)):
                            info["fichiers"].update(m.strip() for m in _FICHIER.findall(texte))
                    except ValueError:
                        pass
    except OSError:
        pass
    dernier = None
    for l in reversed(commun.fin_fichier(chemin)):
        if '"task_' in l or '"turn_aborted"' in l:
            try:
                o = json.loads(l)
            except ValueError:
                continue
            dernier = ((o.get("payload") or {}).get("type"), commun.depuis_iso(o.get("timestamp")))
            break
    info["dernier"] = dernier
    return info


def sessions(procs, depuis):
    r = racine()
    app = [p for p in procs if _est_proc(p)]
    res = []
    for t in _fils(r, depuis):
        if t.get("title") == "Guardian review" or t.get("attached_thread_parent_id") or (t.get("thread_source") not in (None, "user")):
            continue  # sous-fils automatiques
        ro = (t.get("rollout_path") or "").replace("\\\\?\\", "")
        info = _rollout(ro) if ro and os.path.exists(ro) else {"fichiers": set(), "dernier": None}
        mt = commun.mtime(ro) or t.get("updated_at")
        ev, ts = info.get("dernier") or (None, None)
        age = commun.maintenant() - (mt or 0)
        if t.get("source") == "exec" and ev == "task_complete":
            statut, fiab, preuve = "termine", "certain", "exécution non interactive (codex exec) terminée"
        elif t.get("source") == "exec" and age > 1800:
            statut, fiab, preuve = "interrompu", "probable", f"codex exec sans fin de tâche (dernier événement : {ev})"
        elif ev == "turn_aborted":
            statut, fiab, preuve = "interrompu", "certain", "dernier événement : turn_aborted"
        elif ev == "task_started" and age < 1800:
            statut, fiab, preuve = "en-cours", "probable", f"tour lancé, rollout actif il y a {int(age // 60)} min"
        elif ev == "task_started":
            statut, fiab, preuve = "inconnu", "probable", "tour lancé jamais terminé, inactif (arrêt brutal ?)"
        elif ev == "task_complete" and t.get("_non_lu"):
            statut, fiab, preuve = "attente-reponse", "probable", "dernier tour terminé, résultat non lu"
        elif ev == "task_complete" and app:
            statut, fiab, preuve = "pause", "probable", "dernier tour terminé et lu ; fil réouvrable dans l'application"
        elif app:
            statut, fiab, preuve = "inconnu", "supposition", "aucun événement de tour lisible, application ouverte"
        else:
            statut, fiab, preuve = "arrete", "probable", "aucun processus Codex"
        res.append(session(
            id_natif=t["id"], agent=NOM, fournisseur=t.get("model_provider") or FOURNISSEUR,
            modele=t.get("model"), version_cli=t.get("cli_version"),
            pid=app[0]["pid"] if len(app) == 1 else None,
            cwd=info.get("cwd") or (t.get("cwd") or "").replace("\\\\?\\", ""),
            titre=commun.court((t.get("title") or "").replace("#", ""), 90),
            debut=t.get("created_at"), derniere_activite=mt, statut=statut, fiabilite=fiab,
            preuve=preuve + f" ; source={t.get('source')}", fichiers=sorted(info["fichiers"]),
            transcript=ro, reprise=f"codex resume {t['id']}", branche_declaree=t.get("git_branch")))
    return res
