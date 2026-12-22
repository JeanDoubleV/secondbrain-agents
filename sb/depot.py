"""Informations Git d'un répertoire de travail (lecture seule, avec délai court)."""
import re
import subprocess

from . import commun

_cache = {}


def _git(cwd, *args):
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=off", "-C", cwd, *args], capture_output=True, text=True,
                           timeout=8, encoding="utf-8", errors="replace", **commun.SANS_FENETRE)
        return r.stdout.rstrip("\n") if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _origine(url):
    """Identité du dépôt indépendante de la machine : hôte/chemin, sans identifiants ni .git."""
    if not url:
        return None
    url = url.strip()
    scp = "://" not in url and re.match(r"^[^/\\]+@[^:]+:", url)  # forme git@hôte:chemin
    u = re.sub(r"^[a-z+]+://", "", url)
    u = re.sub(r"^[^@/]+@", "", u)  # retire utilisateur (et jeton éventuel)
    if scp:
        u = u.replace(":", "/", 1)
    return u.replace("\\", "/").lower().removesuffix(".git").rstrip("/")


def infos(cwd):
    """{depot, branche, worktree, modifies[]} ou {} si pas de dépôt ou chemin réseau."""
    if not cwd or str(cwd).startswith("\\\\") or str(cwd).startswith("//"):
        return {}
    if cwd in _cache:
        return _cache[cwd]
    top = _git(cwd, "rev-parse", "--show-toplevel")
    if not top:
        _cache[cwd] = {}
        return {}
    gd = _git(cwd, "rev-parse", "--absolute-git-dir") or ""
    commun_dir = _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir") or gd
    statut = _git(top, "status", "--porcelain=v1") or ""
    modifies = [l[3:].strip().strip('"') for l in statut.splitlines()[:300] if len(l) > 3]
    r = {"depot": commun.norm(top), "branche": _git(cwd, "branch", "--show-current") or "(détachée)",
         "worktree": commun.norm(gd) != commun.norm(commun_dir), "modifies": modifies,
         "origine": _origine(_git(top, "remote", "get-url", "origin")),
         # identité commune à tous les clones, même sans remote : premier commit racine
         "racine_git": ((_git(top, "rev-list", "--max-parents=0", "HEAD") or "").split() or [None])[0]}
    _cache[cwd] = r
    return r
