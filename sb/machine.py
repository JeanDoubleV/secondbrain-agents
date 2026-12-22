"""Identité stable de la machine et liste des processus (Windows et Linux)."""
import json
import os
import platform
import socket
import subprocess
import uuid

from . import commun


def identite():
    f = commun.dossier_etat() / "machine.json"
    m = commun.lire_json(f)
    if not m:
        m = {"machine_id": str(uuid.uuid4()), "nom": socket.gethostname().lower(),
             "cree": commun.iso(commun.maintenant())}
        commun.ecrire_atomique(f, json.dumps(m, ensure_ascii=False, indent=1))
    rel = platform.release().lower()
    m = dict(m)
    m.update(os=platform.system().lower(), version_os=platform.release(),
             wsl="microsoft" in rel, collecte_via_ssh=bool(os.environ.get("SSH_CONNECTION")),
             python=platform.python_version(), ip_tailscale=_ip_tailscale())
    return m


def _ip_tailscale():
    """Adresses Tailscale de la machine : servent à nommer l'origine des sessions SSH."""
    try:
        r = subprocess.run(["tailscale", "ip"], capture_output=True, text=True, timeout=5, **commun.SANS_FENETRE)
        return r.stdout.split() if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        return []


_FILTRE = "claude|codex|gemini|vibe|node|opencode|freebuff|agy|antigravity"


def processus():
    """[{pid, ppid, nom, cmd, debut (epoch), ssh}] des processus susceptibles d'être des agents."""
    if os.environ.get("SB_PROCESSUS"):  # tests : liste fournie en JSON
        with open(os.environ["SB_PROCESSUS"], encoding="utf-8") as f:
            return json.load(f)
    if os.name == "nt":
        return _processus_windows()
    return _processus_linux()


def _processus_windows():
    ps = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-CimInstance Win32_Process | Where-Object { $_.Name -match '%s' -or $_.CommandLine -match '%s' } | "
          "Select-Object ProcessId,ParentProcessId,Name,CommandLine,"
          "@{n='debut';e={[int64]((($_.CreationDate).ToUniversalTime()-[datetime]'1970-01-01').TotalSeconds)}} | "
          "ConvertTo-Json -Compress" % (_FILTRE, _FILTRE))
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                             capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace", **commun.SANS_FENETRE).stdout
        brut = json.loads(out or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    if isinstance(brut, dict):
        brut = [brut]
    return [{"pid": p["ProcessId"], "ppid": p["ParentProcessId"], "nom": p["Name"],
             "cmd": p.get("CommandLine") or "", "debut": p.get("debut"), "ssh": None} for p in brut]


def _processus_linux():
    import re
    try:
        btime = next(int(l.split()[1]) for l in open("/proc/stat") if l.startswith("btime"))
        tick = os.sysconf("SC_CLK_TCK")
    except (OSError, StopIteration, ValueError):
        return []
    res = []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            cmd = open(f"/proc/{d}/cmdline", "rb").read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
            if not re.search(_FILTRE, cmd):
                continue
            stat = open(f"/proc/{d}/stat").read()
            champs = stat[stat.rindex(")") + 2:].split()
            ssh = None
            try:
                env = open(f"/proc/{d}/environ", "rb").read().split(b"\0")
                ssh = next((e[15:].decode() for e in env if e.startswith(b"SSH_CONNECTION=")), None)
            except OSError:
                pass
            res.append({"pid": int(d), "ppid": int(champs[1]), "nom": os.path.basename(cmd.split(" ")[0]),
                        "cmd": cmd, "debut": btime + int(champs[19]) / tick, "ticks": int(champs[19]), "ssh": ssh})
        except (OSError, ValueError, IndexError):
            continue
    return res
