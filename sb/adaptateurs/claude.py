"""Claude Code (checked on 2.1.330 to 2.1.332, Windows).

Sources: ~/.claude/sessions/<pid>.json (state published by each live CLI: busy/idle/shell/waiting,
procStart to rule out a reused PID) and ~/.claude/projects/<cwd>/<id>.jsonl (transcript).
"""
import glob
import json
import os
import re

from .. import commun
session = commun.session

NOM = "claude-code"
FOURNISSEUR = "anthropic"
CAPACITES = {
    "etat_vivant": "yes: sessions/<pid>.json (busy, idle, shell, waiting)",
    "pid": "yes, checked against the process start time",
    "transcript": "yes: projects/<cwd>/<id>.jsonl",
    "titre": "yes (ai-title, custom-title)",
    "modele": "yes (assistant messages)",
    "fichiers_modifies": "yes (tools: Edit, Write, MultiEdit, NotebookEdit)",
    "fin_explicite": "yes if the SessionEnd hook is installed (sb hook)",
    "hooks": "yes: SessionStart, Notification (permission), SessionEnd through sb hook",
    "attente_validation": "yes (status waiting, waitingFor permission; else the Notification hook)",
    "reprise": "claude --resume <id>",
}
# "shell": the turn ended but a background command still runs. Headless sessions (-p) publish "idle" instead (2.1.357).
_ETATS = {"busy": ("en-cours", "certain"), "shell": ("arriere-plan", "certain"),
          "idle": ("attente-reponse", "certain"), "waiting": ("attente-reponse", "certain")}
_OUTILS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def racine():
    return commun.accueil() / ".claude"


def _est_cli(p):
    nom = (p.get("nom") or "").lower()
    cmd = p.get("cmd") or ""
    if "--type=" in cmd or "WindowsApps" in cmd:  # desktop app (Electron)
        return False
    if "--ant-search-server" in cmd or "--bg-pty-host" in cmd:  # internal helpers, not sessions
        return False
    # executable name only: shells started by Claude also have "claude" in their command line
    return nom in ("claude", "claude.exe") or "claude-code/cli" in cmd.replace("\\", "/")


def detecter(procs):
    r = racine()
    versions = sorted({(commun.lire_json(f) or {}).get("version") for f in glob.glob(str(r / "sessions" / "*.json"))} - {None})
    bureau = sum(1 for p in procs if (p.get("nom") or "").lower().startswith("claude") and not _est_cli(p))
    return {"installe": r.exists(), "version": versions[-1] if versions else None, "racine": str(r),
            "processus_cli": sum(1 for p in procs if _est_cli(p)), "processus_bureau": bureau}


def _transcript(id_natif):
    t = glob.glob(str(racine() / "projects" / "*" / (id_natif + ".jsonl")))
    return t[0] if t else None


def _lire_transcript(chemin):
    info = {"fichiers": set()}
    try:
        f = open(chemin, encoding="utf-8", errors="replace")
    except OSError:
        return info
    with f:
        for l in f:
            if not ('itle"' in l or '"assistant"' in l or ('"cwd"' in l and "cwd" not in info)):
                continue
            try:
                o = json.loads(l)
            except ValueError:
                continue
            t = o.get("type")
            if t in ("ai-title", "custom-title"):
                titre = o.get("customTitle") or o.get("aiTitle")
                if titre and (t == "custom-title" or "titre_perso" not in info):
                    info["titre"] = titre
                    if t == "custom-title":
                        info["titre_perso"] = True
            if o.get("cwd") and "cwd" not in info:
                info["cwd"] = o["cwd"]
                info["debut"] = commun.depuis_iso(o.get("timestamp"))
            if o.get("version"):
                info["version"] = o["version"]
            if t == "assistant":
                m = o.get("message") or {}
                if m.get("model") and not str(m["model"]).startswith("<"):
                    info["modele"] = m["model"]
                for b in m.get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in _OUTILS:
                        fp = (b.get("input") or {}).get("file_path") or (b.get("input") or {}).get("notebook_path")
                        if fp:
                            info["fichiers"].add(fp)
    return info


def sessions(procs, depuis):
    r = racine()
    vivants = {p["pid"]: p for p in procs if _est_cli(p)}
    res, vus = [], set()

    def ajouter(id_natif, etat=None, proc=None, statut="arrete", fiab="probable", preuve=""):
        if id_natif in vus:
            return
        vus.add(id_natif)
        tr = _transcript(id_natif)
        info = _lire_transcript(tr) if tr else {"fichiers": set()}
        etat = etat or {}
        res.append(session(
            id_natif=id_natif, agent=NOM, fournisseur=FOURNISSEUR, modele=info.get("modele"),
            version_cli=etat.get("version") or info.get("version"),
            pid=proc["pid"] if proc else None, processus_debut=proc.get("debut") if proc else None,
            cwd=etat.get("cwd") or info.get("cwd"), titre=etat.get("name") if etat.get("nameSource") == "user" else info.get("titre") or etat.get("name"),
            debut=(etat.get("startedAt") or 0) / 1000 or info.get("debut"),
            derniere_activite=max(filter(None, [commun.mtime(tr) if tr else None, (etat.get("updatedAt") or 0) / 1000 or None]), default=None),
            statut=statut, fiabilite=fiab, preuve=preuve, fichiers=sorted(info["fichiers"]),
            transcript=tr, reprise=f"claude --resume {id_natif}",
            via_ssh=bool(proc and proc.get("ssh")), origine_ssh=proc.get("ssh") if proc else None))

    from ..hook import evenements
    evs = evenements(NOM)
    # 1. State published by live CLIs
    for f in glob.glob(str(r / "sessions" / "*.json")):
        e = commun.lire_json(f) or {}
        pid, sid = e.get("pid"), e.get("sessionId")
        if not sid:
            continue
        p = vivants.get(pid)
        debut_proc = int(e["procStart"]) / 1e7 - 11644473600 if str(e.get("procStart", "")).isdigit() and int(e["procStart"]) > 1e16 else None
        if p and p.get("ticks") is not None and str(e.get("procStart", "")).isdigit() and int(e["procStart"]) < 1e16:
            if int(e["procStart"]) != p["ticks"]:
                p = None  # Linux: procStart = ticks since boot
        elif p and debut_proc and p.get("debut") and abs(p["debut"] - debut_proc) > 120:
            p = None  # PID reused by another process
        if p:
            statut, fiab = _ETATS.get(e.get("status"), ("inconnu", "supposition"))
            preuve = f"sessions/{os.path.basename(f)} status={e.get('status')} (updated {commun.local((e.get('statusUpdatedAt') or 0) / 1000)}), PID {pid} alive"
            if e.get("status") == "waiting" and "permission" in str(e.get("waitingFor")).lower():
                statut = "attente-validation"
            n = evs.get(sid) or {}
            if (n.get("evenement") == "Notification" and "permission" in str(n.get("raison")).lower()
                    and (n.get("ts") or 0) >= (commun.mtime(_transcript(sid) or "") or 0) - 5 and e.get("status") != "busy"):
                statut, fiab, preuve = "attente-validation", "certain", f"Notification hook: {n.get('raison')} at {commun.local(n['ts'])}"
            ajouter(sid, e, p, statut, fiab, preuve)
    # 2. Live CLIs without a published state (e.g. --resume after an update)
    for p in vivants.values():
        m = re.search(r"--resume[ =]([0-9a-f-]{36})", p.get("cmd") or "")
        if m:
            ajouter(m.group(1), None, p, "inconnu", "certain", f"PID {p['pid']} alive (--resume), no published state")
    orphelins = [p for p in vivants.values() if p["pid"] not in {s["pid"] for s in res}]
    for p in orphelins:
        res.append(session(id_natif=f"pid-{p['pid']}-{int(p.get('debut') or 0)}", agent=NOM, fournisseur=FOURNISSEUR,
                           pid=p["pid"], processus_debut=p.get("debut"), statut="inconnu", fiabilite="certain",
                           preuve=f"PID {p['pid']} alive, session cannot be identified", via_ssh=bool(p.get("ssh"))))
    # 3. Recent transcripts without a process (explicit end if the SessionEnd hook recorded it)
    fins = evs
    for tr in glob.glob(str(r / "projects" / "*" / "*.jsonl")):
        mt = commun.mtime(tr)
        if mt and mt >= depuis:
            sid = os.path.basename(tr)[:-6]
            e = fins.get(sid) or {}
            if e.get("evenement") == "SessionEnd" and (e.get("ts") or 0) >= mt - 120:
                ajouter(sid, statut="termine", fiab="certain",
                        preuve=f"end reported by the SessionEnd hook ({e.get('raison')}) at {commun.local(e['ts'])}")
            else:
                ajouter(sid, preuve=f"no process; transcript modified {commun.local(mt)}")
    return res
