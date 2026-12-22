"""Transport facultatif de l'instantané entre machines (dossier local ou SSH).

Rien n'est jamais transmis sans configuration : `pousser()` n'est appelé que si la
configuration contient une clé `pousser`. Hors ligne, échec silencieux et nouvel
essai à la collecte suivante ; rien n'est perdu car l'instantané est complet.
"""
import subprocess

from . import commun


def pousser(cible, nom, texte):
    """Machine occasionnelle : dépose son instantané chez le serveur (« utilisateur@hôte » par SSH, ou dossier local).
    Hors ligne : échec silencieux, nouvel essai à la collecte suivante ; rien n'est perdu (l'instantané est complet)."""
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
