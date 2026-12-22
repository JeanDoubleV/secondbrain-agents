"""Optional transport of the snapshot between machines (local folder or SSH).

Nothing is ever sent without configuration: `pousser()` is only called if the
configuration has a `push` key. Offline, it fails silently and tries again at the
next collection; nothing is lost because the snapshot is complete.
"""
import subprocess

from . import commun


def pousser(cible, nom, texte):
    """Occasional machine: drops its snapshot on the server ("user@host" over SSH, or a local folder).
    Offline: fails silently and tries again at the next collection."""
    if "@" not in cible:
        commun.ecrire_atomique(f"{cible}/{nom}.json", texte)
        return True
    dest = f"SecondBrain/_donnees/machines/{nom}.json"
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", cible,
                            f"cat > {dest}.part && mv {dest}.part {dest}"],
                           input=texte.encode("utf-8"), capture_output=True, timeout=40, **commun.SANS_FENETRE)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
