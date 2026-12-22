"""Common interface of the adapters.

Each module exposes:
  NOM, FOURNISSEUR, CAPACITES (dict: feature -> what is actually supported)
  detecter(procs) -> {installe, version, racine, ...}
  sessions(procs, depuis) -> [dict built by commun.session()]
To add an agent, add a module to the list; to drop one, remove it: its history is kept.
"""
from . import antigravity, claude, codex, freebuff, gemini, opencode, vibe

ADAPTATEURS = [claude, codex, gemini, vibe, opencode, antigravity, freebuff]
