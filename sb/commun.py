"""Outils partagés : temps, chemins, lecture prudente, écriture atomique."""
import datetime as _dt
import fnmatch
import hashlib
import json
import os
import pathlib

# Windows : aucune fenêtre de console pour les sous-processus (exécution en tâche planifiée)
SANS_FENETRE = {"creationflags": 0x08000000} if os.name == "nt" else {}

STATUTS = ("en-cours", "attente-validation", "attente-reponse", "bloque", "pause",
           "termine", "interrompu", "arrete", "inaccessible", "inconnu")


def accueil() -> pathlib.Path:
    """Dossier personnel ; SB_HOME permet aux tests de simuler une machine."""
    return pathlib.Path(os.environ.get("SB_HOME") or pathlib.Path.home())


def dossier_etat() -> pathlib.Path:
    d = pathlib.Path(os.environ.get("SB_ETAT") or accueil() / ".secondbrain")
    d.mkdir(parents=True, exist_ok=True)
    return d


def maintenant() -> float:
    return float(os.environ.get("SB_MAINTENANT") or _dt.datetime.now(_dt.timezone.utc).timestamp())


def iso(ts):
    if ts is None:
        return None
    return _dt.datetime.fromtimestamp(float(ts), _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def depuis_iso(s):
    if not s:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).replace("Z", "+00:00")
    try:
        d = _dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=_dt.timezone.utc)
    return d.timestamp()


def local(ts, fmt="%d/%m %H:%M"):
    if ts is None:
        return "?"
    return _dt.datetime.fromtimestamp(float(ts)).strftime(fmt)


def norm(chemin):
    """Chemin comparable : sans préfixe \\\\?\\, séparateurs unifiés, casse ignorée sous Windows."""
    if not chemin:
        return ""
    c = str(chemin)
    if c.startswith("\\\\?\\"):
        c = c[4:]
    c = c.replace("\\", "/").rstrip("/")
    if len(c) > 1 and c[1] == ":":
        c = c.lower()
    return c


def sous(chemin, racine):
    a, b = norm(chemin), norm(racine)
    return bool(b) and (a == b or a.startswith(b + "/"))


def dans_depot(fichier, depot):
    """Chemin comparable à la racine donnée par Git, qui résout liens et noms courts Windows (RUNNER~1)."""
    if depot and not sous(fichier, depot) and not norm(fichier).startswith("//"):  # jamais d'accès réseau
        reel = os.path.realpath(fichier)
        if sous(reel, depot):
            return norm(reel)
    return norm(fichier)


def correspond(chemin, motifs):
    c = norm(chemin)
    return any(fnmatch.fnmatch(c, norm(m)) or fnmatch.fnmatch(c + "/", norm(m)) for m in motifs)


def empreinte(*parties):
    return hashlib.sha256("\x1f".join(str(p) for p in parties).encode("utf-8")).hexdigest()[:24]


def jeton(valeur):
    """Empreinte d'un dépôt pour l'export minimal. Opaque, pas anonyme : une valeur devinable se retrouve par essais."""
    return empreinte("export", valeur)


def jeton_fichier(fichier, depot):
    """Empreinte du chemin relatif au clone, casse ignorée : identique d'un clone à l'autre."""
    f, d = norm(fichier), norm(depot)
    return jeton((f[len(d) + 1:] if d and f.startswith(d + "/") else f).lower())


def lire_json(chemin, defaut=None):
    try:
        return json.loads(pathlib.Path(chemin).read_text("utf-8"))
    except (OSError, ValueError):
        return defaut


def ecrire_atomique(chemin, texte):
    p = pathlib.Path(chemin)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(texte, "utf-8")
    os.replace(tmp, p)


def fin_fichier(chemin, octets=262144):
    """Dernières lignes d'un gros fichier, sans tout charger."""
    with open(chemin, "rb") as f:
        f.seek(0, 2)
        taille = f.tell()
        f.seek(max(0, taille - octets))
        brut = f.read().decode("utf-8", "replace")
    lignes = brut.splitlines()
    return lignes[1:] if taille > octets else lignes


def premiere_ligne_json(chemin):
    try:
        with open(chemin, encoding="utf-8", errors="replace") as f:
            return json.loads(f.readline())
    except (OSError, ValueError):
        return {}


def court(texte, n=90):
    t = " ".join(str(texte or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def mtime(chemin):
    try:
        return os.path.getmtime(chemin)
    except OSError:
        return None


CHAMPS_SESSION = ("id_natif", "agent", "fournisseur", "modele", "version_cli", "pid", "processus_debut",
                  "cwd", "titre", "debut", "derniere_activite", "statut", "fiabilite", "preuve",
                  "fichiers", "transcript", "reprise", "via_ssh")


def session(**kw):
    s = {c: None for c in CHAMPS_SESSION}
    s["fichiers"] = []
    s.update(kw)
    return s
