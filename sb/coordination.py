"""Consolidation des instantanés de toutes les machines, conflits, péremption, tableau de bord.

Fonctions déterministes : aucun LLM. Le tableau est régénéré entièrement à chaque passage.
"""
import glob
import os

from . import commun
from .coffre import date_citee_max, perimes, projets, rattacher  # noqa: F401  (API historique)

SEUIL_FRAIS = 900          # une machine non observée depuis 15 min est « inaccessible »
FENETRE_CONFLIT = 4 * 3600  # activité récente prise en compte pour les conflits
VIVANTS = ("en-cours", "attente-validation", "attente-reponse")
LIBELLES = {"en-cours": "en cours", "attente-validation": "attend une validation",
            "attente-reponse": "attend une réponse", "bloque": "bloquée", "pause": "en pause",
            "termine": "terminée", "interrompu": "interrompue", "arrete": "arrêtée (fin non qualifiée)",
            "inaccessible": "inaccessible", "inconnu": "inconnu"}


# ---------- chargement et fusion ----------
def charger(dossier):
    res = []
    for f in sorted(glob.glob(os.path.join(dossier, "*.json"))):
        j = commun.lire_json(f)
        if j and j.get("format", "").startswith("secondbrain.instantane") and (j.get("machine") or {}).get("machine_id"):
            res.append(j)
    return res


def consolider(instantanes, maint=None):
    maint = maint or commun.maintenant()
    machines, sessions, transitions, depots = {}, {}, {}, {}
    for inst in instantanes:
        m = inst["machine"]
        prec = machines.get(m["machine_id"])
        if prec and prec["genere"] >= inst["genere"]:
            continue
        frais = maint - inst["genere"] <= SEUIL_FRAIS
        machines[m["machine_id"]] = {**m, "genere": inst["genere"], "frais": frais, "agents": inst.get("agents", {})}
        depots.update(inst.get("depots") or {})
        for t in inst.get("transitions") or []:
            transitions[t["id"]] = t  # même id = même événement : pas de doublon après resynchronisation
        for s in inst.get("sessions") or []:
            s = dict(s)
            s["statut_affiche"] = s.get("statut")
            if not frais and (s.get("statut") in VIVANTS or s.get("pid")):
                s["statut_affiche"] = "inaccessible"
                s["preuve"] = (s.get("preuve") or "") + f" ; machine non observée depuis {commun.local(inst['genere'])}"
            anc = sessions.get(s["cle"])
            if not anc or (anc.get("observe_le") or 0) <= (s.get("observe_le") or 0):
                sessions[s["cle"]] = s
    ip = {a: m["nom"] for m in machines.values() for a in m.get("ip_tailscale") or []}
    for s in sessions.values():  # origine d'une session SSH : machine dont l'adresse Tailscale a ouvert la connexion
        if s.get("origine_ssh"):
            s["machine_origine"] = ip.get(s["origine_ssh"].split()[0], s["origine_ssh"].split()[0])
    return {"machines": machines, "sessions": list(sessions.values()),
            "transitions": sorted(transitions.values(), key=lambda t: t["horodatage"]), "depots": depots, "maint": maint}


def est_vivante(s):
    return s.get("statut_affiche") in VIVANTS or (s.get("pid") and s.get("statut_affiche") not in ("inaccessible", "arrete"))


# ---------- conflits ----------
def conflits(sessions, depots, maint):
    actives = [s for s in sessions if not s.get("masque") and s.get("depot")
               and (est_vivante(s) or maint - (s.get("derniere_activite") or 0) < FENETRE_CONFLIT)]
    # Un même dépôt peut être cloné sur plusieurs machines : on regroupe par URL origin,
    # et on compare les fichiers par chemin relatif à la racine de chaque clone.
    par_depot = {}
    for s in actives:
        par_depot.setdefault(s.get("racine_git") or s.get("origine") or s["depot"], []).append(s)

    def rel(f, racine):
        f, racine = commun.norm(f), commun.norm(racine)
        return f[len(racine) + 1:] if f.startswith(racine + "/") else f

    res = []
    for cle, ss in par_depot.items():
        clones = sorted({s["depot"] for s in ss})
        sale = {f.replace("\\", "/").lower() for c in clones for f in depots.get(c, [])}
        touche = {}
        for s in ss:
            for f in s.get("fichiers") or []:
                r = rel(f, s["depot"])
                touche.setdefault(r.lower(), set()).add(s["cle"])
        observes = sorted(f for f, qui in touche.items() if len(qui) > 1 and f in sale)
        croises = sorted(f for f, qui in touche.items() if len(qui) > 1 and f not in sale)
        orphelins = sorted(sale - set(touche))
        if len(ss) < 2 and not orphelins:
            continue
        branches = {s.get("branche") for s in ss}
        res.append({"depot": clones[0] if len(clones) == 1 else cle, "clones": clones,
                    "machines": sorted({s.get("machine") for s in ss}), "sessions": ss,
                    "meme_branche": len(ss) > 1 and len(branches) == 1,
                    "niveau": "observe" if observes else ("potentiel" if len(ss) > 1 else "info"),
                    "fichiers_observes": observes, "fichiers_croises": croises,
                    "non_commites": len(sale), "non_attribues": orphelins})
    return sorted(res, key=lambda c: ("observe", "potentiel", "info").index(c["niveau"]))
