"""Command‑line interface for SecondBrain.

Implemented subset required for the extraction mission:
- ``sb version`` – prints package version (fallback to "dev").
- ``sb collecte`` – runs ``registre.collecter()`` and prints a brief summary.
- ``sb etat --donnees DIR [--detail]`` – loads instantanes from *DIR*, consolidates and lists sessions.
- ``sb conflits --donnees DIR`` – lists observed / potential conflicts.
- ``sb perimes --coffre PATH [--ecart-jours N]`` – reports expired sources.
- ``sb hook AGENT [DOSSIER]`` – processes a hook event from STDIN.
- ``sb alertes --donnees DIR`` – simulates alert handling, prints messages.

All commands operate locally; no network activity is performed unless explicitly configured in ``config.json``.
"""

import argparse
import json
import sys
from pathlib import Path

# Local imports
from . import registre, coordination, alertes, hook, commun


def _print_version() -> None:
    """Print package version.

    Uses ``importlib.metadata`` when the package is installed; otherwise
    falls back to ``dev`` for the source checkout.
    """
    try:
        from importlib import metadata
        version = metadata.version("secondbrain-agents")
    except Exception:
        version = "dev"
    print(version)


def _collecte(args: argparse.Namespace) -> None:
    """Collect current machine data and emit a short summary.

    The full instant‑ane JSON is returned by ``registre.collecter()``; for the CLI we
    only display the number of sessions and a compact status breakdown.
    """
    cfg = registre.config()
    if args.detail:
        cfg["detail"] = args.detail
    if args.diagnostic:
        cfg["diagnostic"] = True
    instant = registre.collecter(cfg)
    sessions = instant.get("sessions", [])
    # Build a simple status count
    counts = {}
    for s in sessions:
        st = s.get("statut", "?")
        counts[st] = counts.get(st, 0) + 1
    print(f"Collecte : {len(sessions)} session(s)")
    for st, nb in sorted(counts.items()):
        print(f"  {st}: {nb}")


def _dossier(chemin: str) -> Path:
    d = Path(chemin).expanduser()
    if not d.is_dir():
        sys.exit(f"sb : dossier introuvable : {chemin}")
    return d


def _etat(args: argparse.Namespace) -> None:
    data_dir = _dossier(args.donnees)
    instantanes = coordination.charger(str(data_dir))
    consolid = coordination.consolider(instantanes)
    sessions = consolid.get("sessions", [])
    detail = args.detail
    for s in sessions:
        line = f"{s.get('machine')}/{s.get('agent')}: {s.get('statut_affiche')}"
        if detail:
            line += f" | title={s.get('titre')} cwd={s.get('cwd')}"
        print(line)


def _conflits(args: argparse.Namespace) -> None:
    data_dir = _dossier(args.donnees)
    instantanes = coordination.charger(str(data_dir))
    consolid = coordination.consolider(instantanes)
    conflits = coordination.conflits(consolid.get("sessions", []), consolid.get("depots", {}), consolid.get("maint"))
    for c in conflits:
        ligne = f"{c['niveau'].upper():9} sessions={len(c['sessions'])} machines={','.join(c['machines'])} fichiers_communs={len(c['fichiers_observes'])}"
        if args.detail:
            ligne += f" depot={c['depot']} fichiers=[{', '.join(c['fichiers_observes'])}]"
        print(ligne)


def _perimes(args: argparse.Namespace) -> None:
    coffre_path = Path(args.coffre).expanduser()
    projs = coordination.projets(str(coffre_path))
    maint = commun.maintenant()
    perimes = coordination.perimes(projs, maint, ecart_jours=args.ecart_jours)
    for p in perimes:
        print(f"{p['projet']}: {p['source']} -> {p['date']} (ref {p['reference']})")


def _hook(args: argparse.Namespace) -> None:
    sortie = str(Path(args.dossier).expanduser()) if args.dossier else None
    # ``hook.main`` returns an exit code; we forward it.
    rc = hook.main(args.agent, sortie)
    sys.exit(rc)


def _alertes(args: argparse.Namespace) -> None:
    data_dir = _dossier(args.donnees)
    # Ne passe pas par ``alertes.traiter`` : il marquerait ces alertes comme déjà envoyées.
    nouvelles = alertes.a_envoyer(coordination.consolider(coordination.charger(str(data_dir))), set())
    for cle, texte in nouvelles:
        print(texte if args.detail else cle.split(":", 1)[0])
    print(f"{len(nouvelles)} alerte(s), aucune envoyée")


def main(argv=None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # console Windows cp1252
    parser = argparse.ArgumentParser(prog="sb", description="SecondBrain command‑line interface")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # version
    sub.add_parser("version", help="affiche la version du paquet")

    # collecte
    sub_collecte = sub.add_parser("collecte", help="collecte locale et résume")
    sub_collecte.add_argument("--detail", choices=["minimal", "complet"], help="contenu de l'instantané exporté (défaut : config.json, sinon minimal)")
    sub_collecte.add_argument("--diagnostic", action="store_true", help="conserve le texte complet des exceptions")
    sub_collecte.set_defaults(func=_collecte)

    # etat
    sub_etat = sub.add_parser("etat", help="consolide les instantanés d'un dossier")
    sub_etat.add_argument("--donnees", required=True, help="dossier contenant les *.json exportés")
    sub_etat.add_argument("--detail", action="store_true", help="affiche les champs sensibles")
    sub_etat.set_defaults(func=_etat)

    # conflits
    sub_conflits = sub.add_parser("conflits", help="liste les conflits observés / potentiels")
    sub_conflits.add_argument("--donnees", required=True, help="dossier contenant les instantanés")
    sub_conflits.add_argument("--detail", action="store_true", help="affiche dépôt et fichiers")
    sub_conflits.set_defaults(func=_conflits)

    # perimes
    sub_perimes = sub.add_parser("perimes", help="détecte les sources périmées d'un coffre")
    sub_perimes.add_argument("--coffre", required=True, help="chemin du coffre Obsidian")
    sub_perimes.add_argument("--ecart-jours", type=int, default=3, help="écart en jours pour considérer une source comme périmée")
    sub_perimes.set_defaults(func=_perimes)

    # hook
    sub_hook = sub.add_parser("hook", help="traite un événement de hook d'agent depuis STDIN")
    sub_hook.add_argument("agent", help="nom de l'agent (ex. claude-code)")
    sub_hook.add_argument("dossier", nargs="?", help="dossier de sortie (optionnel)")
    sub_hook.set_defaults(func=_hook)

    # alertes
    sub_alertes = sub.add_parser("alertes", help="liste les alertes sans les envoyer")
    sub_alertes.add_argument("--donnees", required=True, help="dossier contenant les instantanés")
    sub_alertes.add_argument("--detail", action="store_true", help="affiche le texte des alertes")
    sub_alertes.set_defaults(func=_alertes)

    args = parser.parse_args(argv)
    if args.cmd == "version":
        _print_version()
    else:
        # delegate to command‑specific function
        args.func(args)


if __name__ == "__main__":
    main()
