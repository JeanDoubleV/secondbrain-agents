"""Git information about a working directory (read-only, short timeout)."""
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
    """Machine-independent repository identity: host/path, without credentials or .git."""
    if not url:
        return None
    url = url.strip()
    scp = "://" not in url and re.match(r"^[^/\\]+@[^:]+:", url)  # git@host:path form
    u = re.sub(r"^[a-z+]+://", "", url)
    u = re.sub(r"^[^@/]+@", "", u)  # drop the user (and any token)
    if scp:
        u = u.replace(":", "/", 1)
    return u.replace("\\", "/").lower().removesuffix(".git").rstrip("/")


def infos(cwd):
    """{depot, branche, worktree, modifies[]}, or {} if there is no repository or for a network path."""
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
    r = {"depot": commun.norm(top), "branche": _git(cwd, "branch", "--show-current") or "(detached)",
         "worktree": commun.norm(gd) != commun.norm(commun_dir), "modifies": modifies,
         "origine": _origine(_git(top, "remote", "get-url", "origin")),
         # identity shared by all clones, even without a remote: first root commit
         "racine_git": ((_git(top, "rev-list", "--max-parents=0", "HEAD") or "").split() or [None])[0]}
    _cache[cwd] = r
    return r
