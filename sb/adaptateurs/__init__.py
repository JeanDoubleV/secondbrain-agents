"""Interface commune des adaptateurs.

Chaque module expose :
  NOM, FOURNISSEUR, CAPACITES (dict : fonctionnalité -> ce qui est réellement pris en charge)
  detecter(procs) -> {installe, version, racine, ...}
  sessions(procs, depuis) -> [dict produit par commun.session()]
Ajouter un agent = ajouter un module à la liste ; en retirer un = l'enlever, l'historique reste.
"""
from . import antigravity, claude, codex, freebuff, gemini, opencode, vibe

ADAPTATEURS = [claude, codex, gemini, vibe, opencode, antigravity, freebuff]
