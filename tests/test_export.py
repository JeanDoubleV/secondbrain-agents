"""Minimal export, CLI and transport: synthetic data only, no network."""
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_sb import T0, Machine, _git_depot  # noqa: E402
from sb import cli, commun, coordination as co, hook, registre  # noqa: E402

SECRET = "SECRETSYNTHETIQUE"
SID = "abababab-0000-0000-0000-00000000000"


def machine_piegee(nom="pc", **kw):
    """The marker is placed in every field the collector can read."""
    m = Machine(nom, **kw)
    dep = _git_depot(m.home / SECRET, [f"{SECRET}.md"])
    subprocess.run(["git", "-C", dep, "remote", "add", "origin", f"https://example.invalid/{SECRET}.git"], check=True)
    for i in "12":
        m.claude(SID + i, dep, pid=2000 + int(i), status="busy", fichiers=[f"{dep}/{SECRET}.md"], titre=SECRET)
    for p in m.procs:
        p["cmd"] = f"claude --cle {SECRET}"
    return m, dep


def exporte(m):
    return (m.home / ".secondbrain" / "export" / f"{m.nom}.json").read_text("utf-8")


def lancer(*args):
    s = io.StringIO()
    with contextlib.redirect_stdout(s):
        cli.main(list(args))
    return s.getvalue()


class TestExportMinimal(unittest.TestCase):
    def test_aucune_fuite_par_defaut(self):
        m, _ = machine_piegee(detail=None)
        complet = m.collecter()
        self.assertIn(SECRET, json.dumps(complet), "the trap must be present internally")
        for texte in (exporte(m), (m.sortie / "pc.json").read_text("utf-8")):
            self.assertNotIn(SECRET.lower(), texte.lower())
            self.assertNotIn(SID, texte)
            self.assertNotIn(json.dumps(str(m.home))[1:-1].lower(), texte.lower())
            self.assertNotIn(commun.norm(m.home), texte)

    def test_champ_inconnu_jamais_exporte(self):
        m, _ = machine_piegee(detail="minimal")
        inst = m.collecter()
        inst["sessions"][0]["nouveau"] = inst["machine"]["nouveau"] = inst["nouveau"] = SECRET
        self.assertNotIn(SECRET, json.dumps(registre._minimal(inst)))

    def test_complet_est_explicite(self):
        m, _ = machine_piegee(detail="complet")
        m.collecter()
        self.assertIn(SECRET, exporte(m))

    def test_erreur_masquee_sauf_diagnostic(self):
        for diagnostic in (False, True):
            m = Machine("pc", detail="minimal")
            m.env()
            with mock.patch("sb.adaptateurs.codex.detecter", side_effect=RuntimeError(SECRET)):
                inst = registre.collecter({**registre.config(), "diagnostic": diagnostic})
            self.assertIn("claude-code", inst["agents"])  # the other adapters keep going
            self.assertEqual(SECRET in exporte(m), diagnostic)

    def test_conflit_detecte_entre_clones_minimaux(self):
        charges = []
        for nom in ("pc", "serveur"):
            m = Machine(nom, detail="minimal")
            d = _git_depot(m.home / nom, ["Note.md", "autre.md"])
            subprocess.run(["git", "-C", d, "remote", "add", "origin", "https://example.invalid/x.git"], check=True)
            m.claude(SID + "3", d, pid=2100, status="busy", fichiers=[f"{d}/Note.md"])
            m.collecter()
            charges += co.charger(str(m.sortie))
        c = co.consolider(charges, T0)
        x = co.conflits(c["sessions"], c["depots"], T0)[0]
        self.assertEqual((x["niveau"], x["machines"], len(x["fichiers_observes"])), ("observe", ["pc", "serveur"], 1))
        self.assertEqual(x["non_commites"], 2)

    def test_conflit_par_un_chemin_equivalent(self):
        """Git returns the real path; the agent may have recorded a link (or a Windows short name, RUNNER~1)."""
        m = Machine("pc")
        reel = _git_depot(m.home / "reel", ["a.md"])
        lien = m.home / "lien"
        try:
            os.symlink(reel, lien, target_is_directory=True)
        except OSError:
            self.skipTest("symbolic links not allowed")
        for i, d in (("4", reel), ("5", str(lien))):
            m.claude(SID + i, d, pid=2200 + int(i), status="busy", fichiers=[f"{d}/a.md"])
        c = co.consolider([m.collecter()], T0)
        x = co.conflits(c["sessions"], c["depots"], T0)[0]
        self.assertEqual((x["niveau"], x["fichiers_observes"]), ("observe", ["a.md"]))

    def test_hook_sur_export_minimal(self):
        m, dep = machine_piegee(detail="minimal")
        m.collecter()
        texte = hook.avertissement(dep, "nouvelle", str(m.sortie), T0)
        self.assertIn("2 other session(s)", texte)
        self.assertIn(f"{SECRET}.md", texte)  # name recovered from our own repository, not from the export
        self.assertIn("1 other session(s)", hook.avertissement(dep, SID + "1", str(m.sortie), T0))

    def test_aucune_transmission_sans_configuration(self):
        m, _ = machine_piegee(detail=None)
        with mock.patch("sb.registre.pousser") as p:
            m.collecter()
        p.assert_not_called()


class TestCLI(unittest.TestCase):
    def test_status(self):
        """One command is enough; titles and conflict shown, nothing copied or sent, excluded folder hidden."""
        m, _ = machine_piegee(detail=None)
        m.procs.append({**m.procs[0], "pid": 2999})  # live process without a session
        m.procs.append({**m.procs[0], "pid": 2998, "cmd": "claude.exe --ant-search-server"})  # internal helper
        m.env()
        with mock.patch("sb.registre.pousser") as p:
            s = lancer("status")
        p.assert_not_called()
        self.assertFalse((m.sortie / "pc.json").exists())
        self.assertNotIn("(untitled)", s)
        for attendu in (SECRET, "2 open session(s)", "1 agent process(es) could not be matched", "running", "CONFLICT in"):
            self.assertIn(attendu, s)
        with mock.patch.dict(registre.config.__globals__, EXCLURE_DEFAUT=["*"]):
            self.assertNotIn(SECRET, lancer("status", "--all"))

    def test_notify_une_seule_fois(self):
        """Alert text on stdin, sent once; a failed command is tried again."""
        m, _ = machine_piegee(detail=None)
        m.env()
        recu = m.home / "recu.txt"
        script = m.home / "n.py"
        script.write_text(f"import sys; open({str(recu)!r}, 'ab').write(sys.stdin.buffer.read())", "utf-8")
        lancer("status", "--notify", "exit 3")
        for _ in range(2):
            lancer("status", "--notify", f'"{sys.executable}" "{script}"')
        self.assertEqual(recu.read_text("utf-8").count("Conflict in"), 1)

    def test_watch_relit_git(self):
        """The conflict disappears once the file is committed: the Git cache must not survive a scan."""
        m, dep = machine_piegee(detail=None)
        m.env()
        def attendre(_):
            if attendre.vu:
                raise KeyboardInterrupt
            attendre.vu = True
            subprocess.run(["git", "-C", dep, "add", "."], check=True)
            subprocess.run(["git", "-C", dep, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"], check=True)
        attendre.vu = False
        # replace the module seen by cli only: subprocess also calls time.sleep on Python 3.9
        with mock.patch("sb.cli.time", mock.Mock(sleep=attendre, strftime=lambda f: "12:00:00")):
            s = lancer("status", "--watch")
        self.assertEqual((s.count("Updated"), s.count("CONFLICT")), (2, 1))

    def test_noms_anglais_et_francais(self):
        m, _ = machine_piegee(detail=None)
        m.env()
        self.assertEqual(lancer("collect", "--detail", "full"), lancer("collecte", "--detail", "complet"))
        d = str(m.home / ".secondbrain" / "export")
        for en, fr in (("list", "etat"), ("conflicts", "conflits"), ("alerts", "alertes")):
            self.assertEqual(lancer(en, "--detail"), lancer(fr, "--donnees", d, "--detail"))
            self.assertIn(SECRET.lower(), lancer(en, "--detail").lower() if en != "alerts" else SECRET.lower())

    def test_config_en_anglais(self):
        m = Machine("pc", detail=None)
        m.env()
        (commun.dossier_etat() / "config.json").write_text(json.dumps({"output": "a", "push": "b", "exclude": ["c"]}), "utf-8")
        c = registre.config()
        self.assertEqual((c["sortie"], c["pousser"], c["exclure"]), ("a", "b", ["c"]))

    def test_sorties_minimales_puis_detail(self):
        m, _ = machine_piegee(detail="complet")
        m.env()
        self.assertIn("2 session(s)", lancer("collecte", "--detail", "complet"))
        for cmd in ("etat", "conflits"):
            self.assertNotIn(SECRET.lower(), lancer(cmd, "--donnees", str(m.sortie)).lower())
            self.assertIn(SECRET.lower(), lancer(cmd, "--donnees", str(m.sortie), "--detail").lower())

    def test_collecte_minimale_forcee(self):
        m, _ = machine_piegee(detail="complet")
        m.env()
        lancer("collecte", "--detail", "minimal")
        self.assertNotIn(SECRET, exporte(m))

    def test_alertes_ne_marque_rien_comme_envoye(self):
        m, _ = machine_piegee(detail="complet")
        m.collecter()
        for _ in range(2):  # the second read must give the same answer
            s = lancer("alertes", "--donnees", str(m.sortie))
            self.assertIn("1 alert(s), none sent", s)
            self.assertNotIn(SECRET, s)
        self.assertFalse((m.home / ".secondbrain" / "alertes-envoyees.json").exists())

    def test_dossier_absent_signale(self):
        with self.assertRaises(SystemExit) as e:
            lancer("etat", "--donnees", os.path.join("inexistant", "x"))
        self.assertIn("not found", str(e.exception))

    def test_perimes(self):
        m = Machine("pc")
        m.env()
        f = m.home / "coffre" / "Projets" / "demo" / "Etat.md"
        f.parent.mkdir(parents=True)
        f.write_text("---\nmaj: 2020-01-01\n---\n# Demo\n", "utf-8")
        self.assertIn("demo: Etat.md -> 2020-01-01", lancer("perimes", "--coffre", str(m.home / "coffre")))


if __name__ == "__main__":
    unittest.main()
