"""Tests on simulated machines (temporary folders). Run: python -m unittest discover -s tests -v"""
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from sb import commun, coordination as co, registre  # noqa: E402

T0 = 1_795_600_000.0  # simulated clock


def ecrire(p, texte):
    p = pathlib.Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(texte, "utf-8")
    return p


class Machine:
    """Fake machine: isolated HOME, state, processes and clock."""

    def __init__(self, nom, procs=(), detail="complet"):
        self.detail = detail  # "complet" (full): original format
        self.dir = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self.dir.name)
        self.nom = nom
        self.procs = list(procs)
        self.sortie = self.home / "sortie"

    def env(self, maint=T0):
        ecrire(self.home / "procs.json", json.dumps(self.procs))
        ecrire(self.home / ".secondbrain" / "config.json", json.dumps({"sortie": str(self.sortie), "fenetre_jours": 7, **({"detail": self.detail} if self.detail else {})}))
        if not (self.home / ".secondbrain" / "machine.json").exists():
            ecrire(self.home / ".secondbrain" / "machine.json", json.dumps({"machine_id": "id-" + self.nom, "nom": self.nom}))
        os.environ.update(SB_HOME=str(self.home), SB_ETAT=str(self.home / ".secondbrain"),
                          SB_PROCESSUS=str(self.home / "procs.json"), SB_MAINTENANT=str(maint))
        os.environ.pop("CODEX_HOME", None)

    def collecter(self, maint=T0):
        self.env(maint)
        return registre.collecter()

    def claude(self, sid, cwd, pid=None, status=None, fichiers=(), mtime=T0, titre="t"):
        lignes = [{"type": "ai-title", "aiTitle": titre, "sessionId": sid},
                  {"type": "user", "cwd": cwd, "timestamp": "2026-11-25T10:00:00Z", "version": "2.1.332", "message": {}}]
        for f in fichiers:
            lignes.append({"type": "assistant", "message": {"model": "claude-x", "content": [
                {"type": "tool_use", "name": "Edit", "input": {"file_path": f}}]}})
        tr = ecrire(self.home / ".claude" / "projects" / "slug" / f"{sid}.jsonl", "\n".join(map(json.dumps, lignes)))
        os.utime(tr, (mtime, mtime))
        if pid:
            debut = T0 - 3600
            ecrire(self.home / ".claude" / "sessions" / f"{pid}.json", json.dumps({
                "pid": pid, "sessionId": sid, "cwd": cwd, "status": status, "version": "2.1.332",
                "procStart": str(int((debut + 11644473600) * 1e7)), "startedAt": debut * 1000, "updatedAt": mtime * 1000}))
            self.procs.append({"pid": pid, "ppid": 1, "nom": "claude.exe", "cmd": "claude", "debut": debut, "ssh": None})


def _git_depot(d, fichiers):
    subprocess.run(["git", "init", "-q", str(d)], check=True)
    for f in fichiers:
        ecrire(pathlib.Path(d) / f, "x")
    return str(d)


class TestRegistre(unittest.TestCase):
    def test_deux_projets_et_statuts_claude(self):
        m = Machine("pc")
        m.claude("aaaaaaaa-0000-0000-0000-000000000001", str(m.home / "projA"), pid=101, status="busy")
        m.claude("aaaaaaaa-0000-0000-0000-000000000002", str(m.home / "projB"), pid=102, status="idle")
        m.claude("aaaaaaaa-0000-0000-0000-000000000003", str(m.home / "projC"))  # no process
        m.procs.append({"pid": 103, "ppid": 101, "nom": "bash.exe", "cmd": "bash -c source /c/Users/x/.claude/shell-snapshots/s.sh && /tmp/claude-1/x", "debut": T0, "ssh": None})
        ss = {s["id_natif"][-1]: s for s in m.collecter()["sessions"]}
        self.assertFalse(any(k.startswith("pid-") for k in ss), "a shell started by Claude is not a session")
        self.assertEqual(ss["1"]["statut"], "en-cours")
        self.assertEqual(ss["2"]["statut"], "attente-reponse")  # alive but idle: not "running"
        self.assertEqual(ss["3"]["statut"], "arrete")            # not "finished" without proof
        self.assertNotEqual(ss["1"]["cwd"], ss["2"]["cwd"])

    def test_claude_validation_et_tache_de_fond(self):
        m = Machine("pc")
        for i, st in enumerate(("shell", "waiting", "waiting")):
            m.claude(f"aaaaaaaa-0000-0000-0000-00000000000{i}", str(m.home / "p"), pid=400 + i, status=st)
        f = m.home / ".claude" / "sessions" / "401.json"
        f.write_text(json.dumps({**json.loads(f.read_text("utf-8")), "waitingFor": "permission prompt"}), "utf-8")
        inst = m.collecter()
        self.assertEqual({s["id_natif"][-1]: s["statut"] for s in inst["sessions"]},
                         {"0": "arriere-plan", "1": "attente-validation", "2": "attente-reponse"})
        self.assertTrue(all(co.est_vivante({**s, "statut_affiche": s["statut"], "pid": None}) for s in inst["sessions"]))

    def test_pid_reutilise_non_rattache(self):
        m = Machine("pc")
        m.claude("bbbbbbbb-0000-0000-0000-000000000001", "/x", pid=200, status="busy")
        m.procs[-1]["debut"] = T0 - 10  # same PID, another process started later
        s = m.collecter()["sessions"]
        reelle = next(x for x in s if x["id_natif"].startswith("bbbb"))
        self.assertEqual(reelle["statut"], "arrete")

    def test_codex_tours(self):
        m = Machine("pc", [{"pid": 300, "ppid": 1, "nom": "codex.exe", "cmd": "codex app-server", "debut": T0 - 99, "ssh": None}])
        cx = m.home / ".codex"
        db = sqlite3.connect(ecrire(cx / "state_5.sqlite", "") and cx / "state_5.sqlite")
        db.execute("create table threads(id, rollout_path, created_at, updated_at, source, model_provider, cwd, title, archived, model, cli_version, git_branch, thread_source, attached_thread_parent_id)")
        db.execute("create table thread_read_receipts(thread_id, first_unread_turn)")
        for i, (src, ev) in enumerate([("vscode", "task_started"), ("vscode", "turn_aborted"), ("exec", "task_complete"), ("vscode", "task_complete")]):
            ro = ecrire(cx / "sessions" / f"r{i}.jsonl", "\n".join([
                json.dumps({"type": "session_meta", "payload": {"cwd": "/w", "cli_version": "0.1"}}),
                json.dumps({"type": "event_msg", "timestamp": "2026-11-25T10:00:00Z", "payload": {"type": ev}})]))
            os.utime(ro, (T0 - 60, T0 - 60))
            db.execute("insert into threads values(?,?,?,?,?,?,?,?,0,'m','0.1',null,'user',null)", (f"t{i}", str(ro), T0, T0, src, "openai", "/w", f"fil {i}"))
        # t4: every tool call answered; t5: one call without a result for 100 s (maybe an approval prompt); t6: for 10 s
        for i, appels in ((4, [("a", 100, True)]), (5, [("a", 200, True), ("b", 100, False)]), (6, [("a", 10, False)])):
            lignes = [{"type": "session_meta", "payload": {"cwd": "/w"}}, {"type": "event_msg", "payload": {"type": "task_started"}}]
            for cid, age, rendu in appels:
                lignes.append({"type": "response_item", "timestamp": commun.iso(T0 - age), "payload": {"type": "function_call", "call_id": cid}})
                if rendu:
                    lignes.append({"type": "response_item", "timestamp": commun.iso(T0 - age), "payload": {"type": "function_call_output", "call_id": cid}})
            ro = ecrire(cx / "sessions" / f"r{i}.jsonl", "\n".join(map(json.dumps, lignes)))
            os.utime(ro, (T0 - 10, T0 - 10))
            db.execute("insert into threads values(?,?,?,?,'vscode','openai','/w','x',0,'m','0.1',null,'user',null)", (f"t{i}", str(ro), T0, T0))
        db.execute("insert into thread_read_receipts values('t3','turn-9')")
        db.commit()
        db.close()
        st = {s["id_natif"]: s["statut"] for s in m.collecter()["sessions"] if s["agent"] == "codex"}
        self.assertEqual(st, {"t0": "en-cours", "t1": "interrompu", "t2": "termine", "t3": "attente-reponse",
                              "t4": "en-cours", "t5": "inconnu", "t6": "en-cours"})

    def test_vibe_verrou_actif(self):
        m = Machine("pc", [{"pid": 400, "ppid": 1, "nom": "python.exe", "cmd": "python vibe-app-server.exe", "debut": T0 - 99, "ssh": None}])
        base = m.home / ".vibe" / "logs" / "session"
        for sid, fin in (("11111111-1111-1111-1111-111111111111", "receipt_succeeded"), ("22222222-2222-2222-2222-222222222222", "action_intent"),
                         ("33333333-3333-3333-3333-333333333333", "receipt_succeeded")):
            ecrire(base / "unified" / sid / "meta.json", json.dumps({"session_id": sid, "environment": {"working_directory": "/v"}}))
            j = ecrire(base / "unified" / sid / "journal" / "0001.jsonl", json.dumps({"type": "core_input"}) + "\n" + json.dumps({"type": fin}))
            os.utime(j, (T0 - 30, T0 - 30))
        for sid in ("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"):
            ecrire(base / "active" / f"{sid}.lock.json", json.dumps({"session_id": sid, "process_id": 400, "acquired_at": commun.iso(T0 - 95)}))
        st = {s["id_natif"][0]: s["statut"] for s in m.collecter()["sessions"] if s["agent"] == "mistral-vibe"}
        self.assertEqual(st, {"1": "attente-reponse", "2": "en-cours", "3": "arrete"})

    def test_opencode_session_du_processus(self):
        m = Machine("pc", [{"pid": 700, "ppid": 1, "nom": "opencode.exe", "cmd": "opencode", "debut": T0 - 300, "ssh": None}])
        d = m.home / ".local" / "share" / "opencode"
        d.mkdir(parents=True)
        db = sqlite3.connect(d / "opencode.db")
        db.execute("create table session_v2(id, title, directory, model, agent, time_created, time_updated, time_busy, time_idle, idle_outcome, parent_id, time_archived)")
        ms = lambda t: int(t * 1000)
        db.execute("insert into session_v2 values('ouverte','o','/v','{}','build',?,?,?,?,'succeeded',null,null)", (ms(T0 - 200), ms(T0 - 10), ms(T0 - 30), ms(T0 - 10)))
        db.execute("insert into session_v2 values('occupee','b','/v','{}','build',?,?,?,?,null,null,null)", (ms(T0 - 200), ms(T0 - 5), ms(T0 - 5), ms(T0 - 100)))
        db.execute("insert into session_v2 values('ancienne','a','/w','{}','build',?,?,?,?,'succeeded',null,null)", (ms(T0 - 9000), ms(T0 - 8000), ms(T0 - 8100), ms(T0 - 8000)))
        db.commit(); db.close()
        st = {s["id_natif"]: s["statut"] for s in m.collecter()["sessions"] if s["agent"] == "opencode"}
        self.assertEqual(st, {"ouverte": "attente-reponse", "occupee": "en-cours", "ancienne": "arrete"})

    def test_antigravity_conversation_du_processus(self):
        m = Machine("pc", [{"pid": 800, "ppid": 1, "nom": "agy.exe", "cmd": "agy", "debut": T0 - 300, "ssh": None}])
        d = m.home / ".gemini" / "antigravity-cli"
        d.mkdir(parents=True)
        db = sqlite3.connect(d / "conversation_summaries.db")
        db.execute("create table conversation_summaries(conversation_id, title, preview, status, killed, last_modified_time, workspace_uris, parent_conversation_id)")
        h = lambda t: commun.iso(t).replace("T", " ").replace("Z", "")
        for cid, st, tue, t in (("idle", "CASCADE_RUN_STATUS_IDLE", 0, T0 - 10), ("run", "CASCADE_RUN_STATUS_RUNNING", 0, T0 - 5),
                                ("tuee", "CASCADE_RUN_STATUS_IDLE", 1, T0 - 20), ("vieille", "CASCADE_RUN_STATUS_IDLE", 0, T0 - 9000)):
            db.execute("insert into conversation_summaries values(?,?,'',?,?,?,'[\"file:///C:/v\"]','')", (cid, cid, st, tue, h(t)))
        db.commit(); db.close()
        st = {s["id_natif"]: s["statut"] for s in m.collecter()["sessions"] if s["agent"] == "antigravity-cli"}
        self.assertEqual(st, {"idle": "attente-reponse", "run": "en-cours", "tuee": "interrompu", "vieille": "arrete"})

    def test_freebuff_pid_et_fin_de_tour(self):
        debut = T0 - 300
        m = Machine("pc", [{"pid": 900, "ppid": 1, "nom": "freebuff.exe", "cmd": "freebuff", "debut": debut, "ssh": None}])
        nom = commun.iso(debut)[:19].replace(":", "-") + ".000Z"
        for proj, fin in (("a", "Main prompt finished"), ("b", "Start agent base step 2")):
            d = m.home / ".config" / "manicode" / "projects" / proj / "chats" / nom
            ecrire(d / "log.jsonl", json.dumps({"pid": 900, "msg": "x"}) + "\n" + json.dumps({"msg": fin}))
            ecrire(d / "chat-meta.json", json.dumps({"firstPrompt": proj}))
            ecrire(d / "run-state.json", json.dumps({"sessionState": {"fileContext": {"cwd": "/v"}}}))
        st = {s["id_natif"][0]: s["statut"] for s in m.collecter()["sessions"] if s["agent"] == "freebuff"}
        self.assertEqual(st, {"a": "attente-reponse", "b": "en-cours"})
        m.procs[0]["debut"] = T0 - 5000  # PID reused
        st = {s["id_natif"][0]: s["statut"] for s in m.collecter()["sessions"] if s["agent"] == "freebuff"}
        self.assertEqual(st, {"a": "arrete", "b": "arrete"})

    def test_masquage_pro(self):
        m = Machine("pc")
        m.claude("cccccccc-0000-0000-0000-000000000001", "C:/Users/x/private-work/demo", pid=500, status="busy", fichiers=["C:/Users/x/private-work/demo/protected.txt"])
        s = next(x for x in m.collecter()["sessions"] if x.get("masque"))
        self.assertNotIn("id_natif", s)
        self.assertTrue(s["masque"])
        self.assertIsNone(s.get("cwd"))
        self.assertEqual(s["fichiers"], [])

    def test_ssh_linux(self):
        m = Machine("serveur")
        m.claude("dddddddd-0000-0000-0000-000000000001", "/home/example/x", pid=600, status="busy")
        m.procs[-1].update(ssh="192.0.2.2 51000 192.0.2.1 22", nom="claude")
        s = next(x for x in m.collecter()["sessions"] if x["id_natif"].startswith("dddd"))
        self.assertTrue(s["via_ssh"])
        self.assertEqual(s["machine"], "serveur")


class TestCoordination(unittest.TestCase):
    def test_conflit_observe_et_potentiel(self):
        m = Machine("pc")
        dep = _git_depot(m.home / "depot", ["commun.md", "a.md", "b.md"])
        m.claude("eeeeeeee-0000-0000-0000-000000000001", dep, pid=701, status="busy", fichiers=[f"{dep}/commun.md", f"{dep}/a.md"])
        m.claude("eeeeeeee-0000-0000-0000-000000000002", dep, pid=702, status="idle", fichiers=[f"{dep}/commun.md", f"{dep}/b.md"])
        inst = m.collecter()
        c = co.consolider([inst], T0)
        x = co.conflits(c["sessions"], c["depots"], T0)
        self.assertEqual(x[0]["niveau"], "observe")
        self.assertEqual([os.path.basename(f) for f in x[0]["fichiers_observes"]], ["commun.md"])
        self.assertTrue(x[0]["meme_branche"])
        # no shared file: only a possible conflict
        for s in c["sessions"]:
            s["fichiers"] = []
        self.assertEqual(co.conflits(c["sessions"], c["depots"], T0)[0]["niveau"], "potentiel")

    def test_meme_depot_sur_deux_machines(self):
        pc, srv = Machine("pc"), Machine("serveur")
        clones = []
        for m in (pc, srv):
            d = _git_depot(m.home / "cloud", ["logbook.md"])
            subprocess.run(["git", "-C", d, "remote", "add", "origin", "https://fixture:synthetic-token@example.invalid/example/project.git"], check=True)
            clones.append(d)
        pc.claude("a1a1a1a1-0000-0000-0000-000000000001", clones[0], pid=1201, status="busy", fichiers=[clones[0] + "/logbook.md"])
        i1 = pc.collecter()
        srv.claude("a1a1a1a1-0000-0000-0000-000000000002", clones[1], pid=1202, status="idle", fichiers=[clones[1] + "/logbook.md"])
        i2 = srv.collecter()
        self.assertEqual(i1["sessions"][0]["origine"], "example.invalid/example/project")  # token removed
        c = co.consolider([i1, i2], T0)
        x = co.conflits(c["sessions"], c["depots"], T0)[0]
        self.assertEqual((x["niveau"], x["machines"], x["fichiers_observes"]), ("observe", ["pc", "serveur"], ["logbook.md"]))

    def test_machine_hors_ligne_inaccessible_pas_terminee(self):
        m = Machine("serveur")
        m.claude("ffffffff-0000-0000-0000-000000000001", "/srv", pid=801, status="busy")
        inst = m.collecter(T0)
        c = co.consolider([inst], T0 + 3600)  # one hour without news
        s = next(x for x in c["sessions"] if x["id_natif"].startswith("ffff"))
        self.assertEqual(s["statut_affiche"], "inaccessible")
        self.assertFalse(c["machines"]["id-serveur"]["frais"])

    def test_reconnexion_sans_doublon_ni_perte(self):
        m = Machine("portable")
        m.claude("99999999-0000-0000-0000-000000000001", "/p", pid=901, status="busy")
        i1 = m.collecter(T0)
        m.procs.clear()  # the session closes while disconnected
        i2 = m.collecter(T0 + 600)
        c = co.consolider([i1, i2, i1], T0 + 700)  # old snapshot received twice after reconnecting
        ids = [t["id"] for t in c["transitions"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual([t["apres"] for t in c["transitions"] if t["cle"] == i2["sessions"][0]["cle"]], ["en-cours", "arrete"])
        self.assertEqual(len([s for s in c["sessions"] if s["id_natif"].startswith("9999")]), 1)
        self.assertEqual(c["sessions"][0]["statut_affiche"], "arrete")

    def test_machine_occasionnelle_pousse(self):
        central = pathlib.Path(tempfile.mkdtemp()) / "machines"
        m = Machine("portable")
        m.claude("e5e5e5e5-0000-0000-0000-000000000001", "/p", pid=1601, status="busy")
        m.env()
        cfg = registre.config(); cfg["pousser"] = "fixture@host-unreachable.invalid"
        self.assertFalse(registre.collecter(cfg)["poussee"])  # offline: fails without an error
        m.procs.clear()
        m.env(T0 + 600)  # the session closed while disconnected
        cfg["pousser"] = str(central)
        self.assertTrue(registre.collecter(cfg)["poussee"])  # reconnected
        c = co.consolider(co.charger(str(central)), T0 + 700)
        self.assertEqual([t["apres"] for t in c["transitions"]], ["en-cours", "arrete"])  # nothing lost or duplicated

    def test_retrait_fournisseur_garde_historique(self):
        m = Machine("pc")
        m.claude("12121212-0000-0000-0000-000000000001", "/p", pid=1001, status="busy")
        m.collecter(T0)
        import shutil
        shutil.rmtree(m.home / ".claude")  # agent uninstalled
        m.procs.clear()
        m.collecter(T0 + 60)
        db = sqlite3.connect(m.home / ".secondbrain" / "registre.sqlite")
        self.assertEqual(db.execute("select count(*) from sessions").fetchone()[0], 1)
        db.close()

    def test_perime(self):
        d = pathlib.Path(tempfile.mkdtemp())
        ecrire(d / "logbook.md", "## 2026-11-25 : fait")
        ecrire(d / "etat.md", "État au 2026-11-13")
        projs = {"p": {"id": "p", "maj": "2026-11-25", "sources": [str(d / "logbook.md"), str(d / "etat.md")], "chemins": []}}
        r = co.perimes(projs, commun.depuis_iso("2026-11-25T12:00:00Z"))
        self.assertEqual([os.path.basename(x["source"]) for x in r], ["etat.md"])


class TestHook(unittest.TestCase):
    def test_debut_avertit_fin_termine(self):
        import io
        from sb import hook
        m = Machine("pc")
        dep = _git_depot(m.home / "depot", ["a.md"])
        m.claude("b2b2b2b2-0000-0000-0000-000000000001", dep, pid=1301, status="busy", fichiers=[dep + "/a.md"], titre="autre")
        m.collecter()
        sys.stdin = io.StringIO(json.dumps({"hook_event_name": "SessionStart", "session_id": "nouvelle", "cwd": dep, "source": "startup"}))
        sortie = io.StringIO(); vrai, sys.stdout = sys.stdout, sortie
        try:
            hook.main("claude-code", str(m.sortie))
        finally:
            sys.stdout, sys.stdin = vrai, sys.__stdin__
        self.assertIn("1 other session(s)", sortie.getvalue())
        self.assertIn("a.md", sortie.getvalue())
        # reported end: the session is no longer "stopped" but "finished"
        m.procs.clear()
        sys.stdin = io.StringIO(json.dumps({"hook_event_name": "SessionEnd", "session_id": "b2b2b2b2-0000-0000-0000-000000000001", "reason": "prompt_input_exit"}))
        hook.main("claude-code", None)
        sys.stdin = sys.__stdin__
        s = next(x for x in m.collecter(T0 + 60)["sessions"] if x["id_natif"].startswith("b2b2"))
        self.assertEqual((s["statut"], s["fiabilite"]), ("termine", "certain"))

    def test_validation_et_alerte_unique(self):
        import io
        from sb import alertes, hook
        m = Machine("pc")
        m.claude("d4d4d4d4-0000-0000-0000-000000000001", "/x", pid=1501, status="idle", mtime=T0 - 30, titre="demande")
        os.environ["SB_MAINTENANT"] = str(T0)
        sys.stdin = io.StringIO(json.dumps({"hook_event_name": "Notification", "session_id": "d4d4d4d4-0000-0000-0000-000000000001",
                                            "message": "Claude needs your permission to use Bash", "notification_type": "permission_prompt"}))
        m.env(T0)
        hook.main("claude-code", None)
        sys.stdin = sys.__stdin__
        s = next(x for x in m.collecter(T0)["sessions"] if x["id_natif"].startswith("d4d4"))
        self.assertEqual(s["statut"], "attente-validation")
        recus = []
        envoi = lambda t: recus.append(t) or True
        self.assertEqual(alertes.traiter(str(m.sortie), envoi), 1)
        self.assertEqual(alertes.traiter(str(m.sortie), envoi), 0)  # never twice
        self.assertIn("Approval needed", recus[0])

    def test_jamais_d_erreur(self):
        import io
        from sb import hook
        sys.stdin = io.StringIO("pas du json")
        self.assertEqual(hook.main("claude-code", "/inexistant"), 0)
        sys.stdin = sys.__stdin__


