"""Collecte locale -> registre SQLite de la machine -> instantané JSON exportable.

Propriété : la base ~/.secondbrain/registre.sqlite n'est écrite que par le collecteur de sa machine.
Seul l'instantané JSON (un fichier par machine, un seul écrivain) circule entre machines.
"""
import json
import sqlite3

from . import commun, depot, machine
from .adaptateurs import ADAPTATEURS
from .transmission import pousser

VIVANTS = ("en-cours", "attente-validation", "attente-reponse")
EXCLURE_DEFAUT = ["*/private-work", "*/private-work/*"]


def config():
    c = commun.lire_json(commun.dossier_etat() / "config.json") or {}
    for en, fr in (("output", "sortie"), ("push", "pousser"), ("exclude", "exclure")):
        if en in c:
            c[fr] = c.pop(en)
    c.setdefault("exclure", EXCLURE_DEFAUT)
    c.setdefault("fenetre_jours", 7)
    c.setdefault("retention_jours", 90)
    return c


def _base():
    db = sqlite3.connect(commun.dossier_etat() / "registre.sqlite", timeout=10)
    db.executescript("""
      pragma journal_mode=wal;
      create table if not exists sessions(cle text primary key, statut text, derniere_activite real,
                                          observe_le real, json text not null);
      create table if not exists transitions(id text primary key, cle text, avant text, apres text,
                                             horodatage real, preuve text);
    """)
    return db


def _masquer(s):
    garde = ("cle", "agent", "fournisseur", "machine", "machine_id", "statut", "fiabilite",
             "derniere_activite", "observe_le", "pid")
    return {**{k: s.get(k) for k in garde}, "masque": True, "fichiers": []}


def collecter(cfg=None):
    cfg = cfg or config()
    m = machine.identite()
    maint = commun.maintenant()
    depuis = maint - cfg["fenetre_jours"] * 86400
    procs = machine.processus()
    agents, sessions, depots = {}, [], {}
    for a in ADAPTATEURS:
        try:
            agents[a.NOM] = {**a.detecter(procs), "capacites": a.CAPACITES}
            trouvees = a.sessions(procs, depuis)
        except Exception as e:  # un adaptateur cassé ne doit pas bloquer les autres
            agents[a.NOM] = {"erreur": repr(e), "capacites": a.CAPACITES}
            continue
        for s in trouvees:
            s.update(machine=m["nom"], machine_id=m["machine_id"], observe_le=maint,
                     cle=commun.empreinte(m["machine_id"], s["agent"], s["id_natif"]))
            if commun.correspond(s.get("cwd"), cfg["exclure"]) or any(commun.correspond(f, cfg["exclure"]) for f in s["fichiers"]):
                sessions.append(_masquer(s))
                continue
            g = depot.infos(s.get("cwd"))
            s.update(depot=g.get("depot"), branche=g.get("branche"), worktree=g.get("worktree"), origine=g.get("origine"),
                     racine_git=g.get("racine_git"))
            if g.get("depot"):
                depots[g["depot"]] = g["modifies"]
            s["fichiers"] = [commun.dans_depot(f, g.get("depot")) for f in s["fichiers"][:200]]
            sessions.append(s)
    transitions = _enregistrer(sessions, maint)
    instant = {"format": "secondbrain.instantane/1", "machine": m, "genere": maint,
               "agents": agents, "sessions": sessions, "depots": depots,
               "processus_agents": len(procs), "transitions": transitions}
    _exporter(instant, cfg)
    return instant


def _enregistrer(sessions, maint):
    db = _base()
    with db:
        for s in sessions:
            avant = db.execute("select statut from sessions where cle=?", (s["cle"],)).fetchone()
            if not avant or avant[0] != s["statut"]:
                db.execute("insert or ignore into transitions values(?,?,?,?,?,?)",
                           (commun.empreinte(s["cle"], s["statut"], maint), s["cle"], avant[0] if avant else None,
                            s["statut"], maint, s.get("preuve")))
            db.execute("insert or replace into sessions values(?,?,?,?,?)",
                       (s["cle"], s["statut"], s.get("derniere_activite"), maint, json.dumps(s, ensure_ascii=False)))
        # sessions sorties de la fenêtre sans fin observée : on garde leur dernier état, sans l'inventer
        limite = maint - config()["retention_jours"] * 86400
        db.execute("delete from sessions where coalesce(derniere_activite, observe_le) < ?", (limite,))
        rows = db.execute("select id,cle,avant,apres,horodatage,preuve from transitions where horodatage >= ? order by horodatage",
                          (maint - 7 * 86400,)).fetchall()
    db.close()
    return [dict(zip(("id", "cle", "avant", "apres", "horodatage", "preuve"), r)) for r in rows]


# Liste blanche : tout champ absent d'ici (titre, cwd, preuve, transcript, reprise, id_natif, pid, ssh, branche...)
# reste sur la machine. Un champ ajouté par un adaptateur n'est donc jamais exporté par accident.
_SESSION_EXPORT = ("cle", "agent", "fournisseur", "machine", "machine_id", "statut", "fiabilite",
                   "debut", "derniere_activite", "observe_le", "masque")


def _minimal(instant, diagnostic=False):
    """Copie exportable. Dépôts et fichiers deviennent des empreintes : les conflits restent détectables par égalité."""
    def session(s):
        r = {k: s[k] for k in _SESSION_EXPORT if k in s}
        r.update({k: commun.jeton(s[k]) for k in ("depot", "origine", "racine_git") if s.get(k)})
        r["fichiers"] = [commun.jeton_fichier(f, s.get("depot")) for f in s.get("fichiers") or []]
        return r

    def agent(a):
        r = {k: a[k] for k in ("installe", "capacites") if k in a}
        if "erreur" in a:
            r["erreur"] = a["erreur"] if diagnostic else "masquée"
        return r

    return {**{k: instant[k] for k in ("format", "genere", "processus_agents")}, "detail": "minimal",
            "machine": {k: instant["machine"].get(k) for k in ("machine_id", "nom", "os")},
            "agents": {n: agent(a) for n, a in instant["agents"].items()},
            "sessions": [session(s) for s in instant["sessions"]],
            "depots": {commun.jeton(d): [commun.jeton_fichier(f, d) for f in fs] for d, fs in instant["depots"].items()},
            "transitions": [{k: t[k] for k in ("id", "cle", "avant", "apres", "horodatage")} for t in instant["transitions"]]}


def _exporter(instant, cfg):
    exporte = instant if cfg.get("detail") in ("full", "complet") else _minimal(instant, cfg.get("diagnostic") is True)
    texte = json.dumps(exporte, ensure_ascii=False, indent=1, default=str)
    nom = instant["machine"]["nom"]
    commun.ecrire_atomique(commun.dossier_etat() / "export" / f"{nom}.json", texte)
    if cfg.get("sortie"):
        commun.ecrire_atomique(f"{cfg['sortie']}/{nom}.json", texte)
    if cfg.get("pousser"):
        instant["poussee"] = pousser(cfg["pousser"], nom, texte)
