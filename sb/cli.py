"""Command-line interface.

French command and option names from the first release still work as aliases.
Everything is local; nothing is sent unless config.json asks for it.
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

from . import alertes, commun, coordination, depot, hook, registre

NIVEAUX = {"observe": "CONFLICT", "potentiel": "POSSIBLE", "info": "INFO"}


def _print_version(args) -> None:
    try:
        from importlib import metadata
        print(metadata.version("secondbrain-agents"))
    except Exception:
        print("dev")


def _libelle(statut):
    return coordination.LIBELLES.get(statut, statut)


def _age(secondes):
    m = max(0, int(secondes // 60))
    return f"{m}m" if m < 60 else f"{m // 60}h" if m < 1440 else f"{m // 1440}d"


def _notifier(commande):
    """The alert goes through stdin, never into the command line: titles may contain shell characters."""
    def envoyer(texte):
        try:
            r = subprocess.run(commande, shell=True, input=(texte + "\n").encode("utf-8"), timeout=30, stdout=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return False
        return r.returncode == 0  # a failed alert is tried again at the next scan
    return envoyer


def _status(args) -> None:
    if args.watch is None:
        print(_scan(args))
        return
    delai = max(5, args.watch)
    try:
        while True:
            depot._cache.clear()  # Git state is cached for one scan only
            texte = _scan(args)
            if sys.stdout.isatty():
                os.system("cls" if os.name == "nt" else "clear")
            print(f"{texte}\n\nUpdated {time.strftime('%H:%M:%S')}, next scan in {delai}s (Ctrl+C to stop)", flush=True)
            time.sleep(delai)
    except KeyboardInterrupt:
        pass


def _scan(args) -> str:
    lignes = []
    cfg = registre.config()
    for cle in ("sortie", "pousser"):  # read-only view: no copy, nothing sent
        cfg.pop(cle, None)
    c = coordination.consolider([registre.collecter(cfg)])
    if args.notify:
        alertes.envoyer_nouvelles(c, _notifier(args.notify))
    # "pid-...": live process that no session trace could be matched to
    connues = [s for s in c["sessions"] if not str(s.get("id_natif")).startswith("pid-")]
    ouvertes = [s for s in connues if coordination.est_vivante(s) or (  # "unknown" may be blocked on the user: show it
        s["statut_affiche"] == "inconnu" and c["maint"] - (s.get("derniere_activite") or 0) < coordination.FENETRE_CONFLIT)]
    montrees = connues if args.all else ouvertes
    if not c["sessions"]:
        return f"No agent session found in the last {cfg['fenetre_jours']} days."
    for s in sorted(montrees, key=lambda s: -(s.get("derniere_activite") or 0)):
        age = _age(c["maint"] - s["derniere_activite"]) if s.get("derniere_activite") else "?"
        if s.get("masque"):
            lieu, titre = "", "(hidden)"
        else:
            lieu = Path(s.get("depot") or s.get("cwd") or "").name + (f" ({s['branche']})" if s.get("branche") else "")
            titre = commun.court(s.get("titre") or "(untitled)", 60)
        lignes.append(f"{s['agent']:<12} {_libelle(s['statut_affiche']):<20} {age:>4}  {commun.court(lieu, 32):<32}  {titre}".rstrip())
    lignes.append(f"{len(ouvertes)} open session(s), {len(connues) - len(ouvertes)} recent"
                  + ("" if args.all else " (--all to list them)"))
    if len(connues) < len(c["sessions"]):
        lignes.append(f"{len(c['sessions']) - len(connues)} agent process(es) could not be matched to a session")
    for x in coordination.conflits(c["sessions"], c["depots"], c["maint"]):
        if x["niveau"] == "observe":
            lignes.append(f"CONFLICT in {Path(x['clones'][0]).name}: uncommitted and touched by several sessions: "
                          + ", ".join(x["fichiers_observes"]))
    return "\n".join(lignes)


def _collect(args) -> None:
    cfg = registre.config()
    if args.detail:
        cfg["detail"] = args.detail
    if args.diagnostic:
        cfg["diagnostic"] = True
    sessions = registre.collecter(cfg).get("sessions", [])
    compte = {}
    for s in sessions:
        compte[s.get("statut", "?")] = compte.get(s.get("statut", "?"), 0) + 1
    print(f"Collected {len(sessions)} session(s)")
    for st, nb in sorted(compte.items()):
        print(f"  {_libelle(st)}: {nb}")


def _consolide(args):
    d = Path(args.data).expanduser() if args.data else commun.dossier_etat() / "export"
    if not d.is_dir():
        sys.exit(f"sb: folder not found: {d}" + ("" if args.data else " (run 'sb collect' first)"))
    return coordination.consolider(coordination.charger(str(d)))


def _list(args) -> None:
    for s in _consolide(args)["sessions"]:
        ligne = f"{s.get('machine')}/{s.get('agent')}: {_libelle(s.get('statut_affiche'))}"
        if args.detail:
            ligne += f" | title={s.get('titre')} cwd={s.get('cwd')}"
        print(ligne)


def _conflicts(args) -> None:
    c = _consolide(args)
    for x in coordination.conflits(c["sessions"], c["depots"], c["maint"]):
        ligne = (f"{NIVEAUX[x['niveau']]:9} sessions={len(x['sessions'])} machines={','.join(x['machines'])} "
                 f"shared_files={len(x['fichiers_observes'])}")
        if args.detail:
            ligne += f" repo={x['depot']} files=[{', '.join(x['fichiers_observes'])}]"
        print(ligne)


def _stale(args) -> None:
    projets = coordination.projets(str(Path(args.vault).expanduser()))
    for p in coordination.perimes(projets, commun.maintenant(), ecart_jours=args.days):
        print(f"{p['projet']}: {p['source']} -> {p['date']} (ref {p['reference']})")


def _hook(args) -> None:
    sys.exit(hook.main(args.agent, str(Path(args.folder).expanduser()) if args.folder else None))


def _alerts(args) -> None:
    # Do not go through ``alertes.traiter``: it would mark these alerts as already sent.
    nouvelles = alertes.a_envoyer(_consolide(args), set())
    for cle, texte in nouvelles:
        print(texte if args.detail else {"validation": "approval", "conflit": "conflict"}[cle.split(":", 1)[0]])
    print(f"{len(nouvelles)} alert(s), none sent")


def main(argv=None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # Windows cp1252 console
    parser = argparse.ArgumentParser(prog="sb", description="See your coding-agent sessions and the files they share.")
    sub = parser.add_subparsers(dest="cmd", required=True, metavar="command")

    def commande(nom, func, aide, *alias, donnees=None):
        p = sub.add_parser(nom, aliases=alias, help=aide, description=aide)
        p.set_defaults(func=func)
        if donnees:
            p.add_argument("--data", "--donnees", metavar="DIR", help="snapshot folder (default: ~/.secondbrain/export)")
            p.add_argument("--detail", action="store_true", help=donnees)
        return p

    p = commande("status", _status, "scan this machine and show open sessions and conflicts")
    p.add_argument("--all", action="store_true", help="also show recent sessions that are no longer open")
    p.add_argument("--watch", nargs="?", type=int, const=30, metavar="SECONDS", help="keep refreshing (default: every 30 seconds)")
    p.add_argument("--notify", metavar="COMMAND", help="run COMMAND once per new alert, with the text on its standard input")
    p = commande("collect", _collect, "scan this machine and write a snapshot", "collecte")
    p.add_argument("--detail", choices=["minimal", "full", "complet"], help="snapshot content (default: config.json, else minimal)")
    p.add_argument("--diagnostic", action="store_true", help="keep full error messages")
    commande("list", _list, "list sessions from the snapshots of one or more machines", "etat", donnees="show titles and paths")
    commande("conflicts", _conflicts, "list conflicts from snapshots", "conflits", donnees="show repository and file names")
    commande("alerts", _alerts, "list pending alerts without sending them", "alertes", donnees="show the alert text")
    p = commande("stale", _stale, "find outdated project notes in an Obsidian-style vault", "perimes")
    p.add_argument("--vault", "--coffre", required=True, metavar="DIR", help="vault folder")
    p.add_argument("--days", "--ecart-jours", type=int, default=3, help="days before a note counts as outdated (default: 3)")
    p = commande("hook", _hook, "handle an agent hook event read from stdin")
    p.add_argument("agent", help="agent name, for example claude-code")
    p.add_argument("folder", nargs="?", help="snapshot folder")
    commande("version", _print_version, "print the version")

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
