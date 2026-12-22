"""Immediate alerts, limited to two cases, each sent only once:
- a session is waiting for approval (one alert per session);
- an observed conflict (same uncommitted file touched by several sessions), per repository and set of files."""
import json
import os

from . import commun, coordination as co


def a_envoyer(c, envoyees):
    res = []
    for s in c["sessions"]:
        if not s.get("masque") and s.get("statut_affiche") == "attente-validation":
            cle = "validation:" + s["cle"]
            if cle not in envoyees:
                res.append((cle, f"Approval needed: {s['agent']} on {s.get('machine')}, \"{commun.court(s.get('titre') or 'untitled', 60)}\". "
                                 f"Resume: {s.get('reprise') or 'unknown'}"))
    for x in co.conflits([s for s in c["sessions"] if not s.get("masque")], c["depots"], c["maint"]):
        if x["niveau"] == "observe":
            cle = "conflit:" + x["depot"] + ":" + ",".join(x["fichiers_observes"])
            if cle not in envoyees:
                res.append((cle, f"Conflict in {os.path.basename(x['clones'][0])}: "
                                 f"{', '.join(os.path.basename(f) for f in x['fichiers_observes'][:5])} touched by "
                                 f"{len(x['sessions'])} sessions and uncommitted."))
    return res


def traiter(donnees, envoyer):
    return envoyer_nouvelles(co.consolider(co.charger(donnees)), envoyer)


def envoyer_nouvelles(c, envoyer):
    f = commun.dossier_etat() / "alertes-envoyees.json"
    envoyees = set(commun.lire_json(f, []))
    nouvelles = a_envoyer(c, envoyees)
    for cle, texte in nouvelles:
        if envoyer(texte):
            envoyees.add(cle)
    commun.ecrire_atomique(f, json.dumps(sorted(envoyees), ensure_ascii=False))
    return len(nouvelles)
