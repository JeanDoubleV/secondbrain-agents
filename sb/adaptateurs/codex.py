"""Codex (checked: codex-cli 0.172.0 and the Codex Desktop app, Windows).

Sources: ~/.codex/state_5.sqlite (threads table, read-only) and the JSONL rollout of each thread
(task_started / task_complete / turn_aborted events, apply_patch calls).
The desktop app serves every thread from one app-server: a PID does not identify a thread.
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
    "etat_vivant": "partial: last rollout event (turn started, finished, aborted) + read receipts",
    "pid": "not per thread (shared app-server); process presence only",
    "transcript": "yes: sessions/YYYY/MM/DD/rollout-*.jsonl",
    "titre": "yes (threads.title)",
    "modele": "yes (threads.model)",
    "fichiers_modifies": "partial: apply_patch only; missing from the Codex Desktop rollouts observed on 2026-11-25",
    "fin_explicite": "no (a thread can always be reopened)",
    "hooks": "notify (end of turn) in config.toml; already used by the app",
    "attente_validation": "not detected: approval requests are not written to the rollout; shown as unknown",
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
        try:  # read receipts: an unread result is really waiting for the user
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
                if "File: " in l:  # paths are escaped in the JSON: search the decoded strings
                    try:
                        for texte in _chaines(json.loads(l)):
                            info["fichiers"].update(m.strip() for m in _FICHIER.findall(texte))
                    except ValueError:
                        pass
    except OSError:
        pass
    dernier = None
    rendus, info["appel_ouvert"] = set(), None
    for l in reversed(commun.fin_fichier(chemin)):
        if '_call' in l:  # a tool call without its output: long command, or approval prompt (Codex does not log those)
            try:
                o = json.loads(l)
            except ValueError:
                continue
            p = o.get("payload") or {}
            if p.get("type") in ("function_call_output", "custom_tool_call_output"):
                rendus.add(p.get("call_id"))
            elif p.get("type") in ("function_call", "custom_tool_call") and p.get("call_id") not in rendus:
                info["appel_ouvert"] = commun.depuis_iso(o.get("timestamp"))  # the oldest one wins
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
            continue  # automatic sub-threads
        ro = (t.get("rollout_path") or "").replace("\\\\?\\", "")
        info = _rollout(ro) if ro and os.path.exists(ro) else {"fichiers": set(), "dernier": None}
        mt = commun.mtime(ro) or t.get("updated_at")
        ev, ts = info.get("dernier") or (None, None)
        age = commun.maintenant() - (mt or 0)
        if t.get("source") == "exec" and ev == "task_complete":
            statut, fiab, preuve = "termine", "certain", "non-interactive run (codex exec) finished"
        elif t.get("source") == "exec" and age > 1800:
            statut, fiab, preuve = "interrompu", "probable", f"codex exec without a task end (last event: {ev})"
        elif ev == "turn_aborted":
            statut, fiab, preuve = "interrompu", "certain", "last event: turn_aborted"
        elif ev == "task_started" and info.get("appel_ouvert") and commun.maintenant() - info["appel_ouvert"] > 30:
            statut, fiab, preuve = "inconnu", "probable", "tool call without a result: long command or approval prompt"
        elif ev == "task_started" and age < 1800:
            statut, fiab, preuve = "en-cours", "probable", f"turn started, rollout active {int(age // 60)} min ago"
        elif ev == "task_started":
            statut, fiab, preuve = "inconnu", "probable", "turn started but never finished, inactive (crash?)"
        elif ev == "task_complete" and t.get("_non_lu"):
            statut, fiab, preuve = "attente-reponse", "probable", "last turn finished, result unread"
        elif ev == "task_complete" and app:
            statut, fiab, preuve = "pause", "probable", "last turn finished and read; thread can be reopened in the app"
        elif app:
            statut, fiab, preuve = "inconnu", "supposition", "no readable turn event, app open"
        else:
            statut, fiab, preuve = "arrete", "probable", "no Codex process"
        res.append(session(
            id_natif=t["id"], agent=NOM, fournisseur=t.get("model_provider") or FOURNISSEUR,
            modele=t.get("model"), version_cli=t.get("cli_version"),
            pid=app[0]["pid"] if len(app) == 1 else None,
            cwd=info.get("cwd") or (t.get("cwd") or "").replace("\\\\?\\", ""),
            titre=commun.court((t.get("title") or "").replace("#", ""), 90),
            debut=t.get("created_at"), derniere_activite=mt, statut=statut, fiabilite=fiab,
            preuve=preuve + f"; source={t.get('source')}", fichiers=sorted(info["fichiers"]),
            transcript=ro, reprise=f"codex resume {t['id']}", branche_declaree=t.get("git_branch")))
    return res
