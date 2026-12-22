"""Hooks d'agents (Claude Code : SessionStart, SessionEnd).

- Enregistre l'événement dans ~/.secondbrain/evenements.jsonl (lu par l'adaptateur : fin explicite).
- Au démarrage : imprime un avertissement si d'autres sessions sont ouvertes sur le même dépôt
  (Claude Code ajoute la sortie standard de SessionStart au contexte de la session).
Ne doit jamais gêner l'agent : toute erreur est avalée, code de sortie 0.
"""
import json
import os
import sys

from . import commun, coordination as co, depot


def _journal(ev):
    with open(commun.dossier_etat() / "evenements.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def evenements(agent):
    """{id_natif: dernier événement} pour un agent."""
    res = {}
    try:
        with open(commun.dossier_etat() / "evenements.jsonl", encoding="utf-8") as f:
            for l in f:
                try:
                    e = json.loads(l)
                except ValueError:
                    continue
                if e.get("agent") == agent and e.get("id_natif"):
                    res[e["id_natif"]] = e
    except OSError:
        pass
    return res


def avertissement(cwd, id_natif, donnees, maint, agent="claude-code"):
    g = depot.infos(cwd)
    cle = g.get("racine_git") or g.get("depot")
    if not cle:
        return ""
    c = co.consolider(co.charger(donnees), maint)
    # l'export minimal n'a pas d'id_natif : reconnaître la session courante par sa clé
    propre = commun.empreinte((commun.lire_json(commun.dossier_etat() / "machine.json") or {}).get("machine_id"), agent, id_natif)
    autres = [s for s in c["sessions"] if not s.get("masque") and s.get("id_natif") != id_natif
              and s["cle"] != propre
              and {cle, commun.jeton(cle)} & {s.get("racine_git"), s.get("depot")} and co.est_vivante(s)]
    if not autres:
        return ""
    sale = {f.replace("\\", "/").lower(): f for f in g.get("modifies", [])}  # minuscules -> nom d'origine
    par_jeton = {commun.jeton(f): nom for f, nom in sale.items()}  # seuls nos propres noms de fichiers sont retrouvés
    L = [f"SecondBrain : {len(autres)} other session(s) open on this repository ({os.path.basename(g['depot'])}). "
         "Do not edit the files they touched without the user's approval; tell the user about the overlap."]
    for s in sorted(autres, key=lambda s: -(s.get("derniere_activite") or 0))[:8]:
        rel = [f[len(s["depot"]) + 1:] for f in (commun.norm(x) for x in s.get("fichiers") or []) if f.startswith(s["depot"] + "/")]
        communs = [sale[f.lower()] for f in rel if f.lower() in sale]
        communs += [par_jeton[f] for f in s.get("fichiers") or [] if f in par_jeton]
        communs = communs[:6]
        L.append(f"- {s['agent']} on {s.get('machine')}, {co.LIBELLES.get(s.get('statut_affiche'))}, "
                 f"\"{commun.court(s.get('titre') or 'untitled', 60)}\", branch {s.get('branche') or 'unknown'}"
                 + (f"; touched files still uncommitted: {', '.join(communs)}" if communs else ""))
    return "\n".join(L)


def main(agent, donnees):
    try:
        p = json.loads(sys.stdin.read() or "{}")
        nom = p.get("hook_event_name") or ""
        ev = {"ts": commun.maintenant(), "agent": agent, "id_natif": p.get("session_id"), "evenement": nom,
              "raison": p.get("source") or p.get("reason") or p.get("notification_type") or commun.court(p.get("message"), 80),
              "cwd": p.get("cwd"), "transcript": p.get("transcript_path")}
        _journal(ev)
        if nom == "SessionStart" and donnees:
            texte = avertissement(p.get("cwd"), p.get("session_id"), donnees, ev["ts"], agent)
            if texte:
                print(texte)
    except Exception:  # ponytail: erreurs silencieuses par principe ; diagnostic = lancer « sb hook » à la main
        pass
    return 0
