"""Alertes Telegram immédiates, limitées à deux cas, chacune envoyée une seule fois :
- une session attend une validation (une alerte par session) ;
- un conflit observé (même fichier modifié par plusieurs sessions, non commité), par dépôt et ensemble de fichiers."""
import json
import os

from . import commun, coordination as co


def a_envoyer(c, envoyees):
    res = []
    for s in c["sessions"]:
        if not s.get("masque") and s.get("statut_affiche") == "attente-validation":
            cle = "validation:" + s["cle"]
            if cle not in envoyees:
                res.append((cle, f"Validation demandée : {s['agent']} sur {s.get('machine')}, « {commun.court(s.get('titre'), 60)} ». "
                                 f"Reprise : {s.get('reprise')}"))
    for x in co.conflits([s for s in c["sessions"] if not s.get("masque")], c["depots"], c["maint"]):
        if x["niveau"] == "observe":
            cle = "conflit:" + x["depot"] + ":" + ",".join(x["fichiers_observes"])
            if cle not in envoyees:
                res.append((cle, f"Conflit observé dans {os.path.basename(x['clones'][0])} : "
                                 f"{', '.join(os.path.basename(f) for f in x['fichiers_observes'][:5])} modifié(s) par "
                                 f"{len(x['sessions'])} sessions, non commité(s). Voir Tableau.md."))
    return res


def traiter(donnees, envoyer):
    f = commun.dossier_etat() / "alertes-envoyees.json"
    envoyees = set(commun.lire_json(f, []))
    nouvelles = a_envoyer(co.consolider(co.charger(donnees)), envoyees)
    for cle, texte in nouvelles:
        if envoyer(texte):
            envoyees.add(cle)
    commun.ecrire_atomique(f, json.dumps(sorted(envoyees), ensure_ascii=False))
    return len(nouvelles)
