"""Lecture facultative d'un coffre de projets (structure « Obsidian ») pour la péremption.

Aucune dépendance à un exécutable Obsidian : la lecture se fait sur des fichiers
(`Projets/*/Etat.md`, frontmatter YAML, dates citées dans les sources). Ces fonctions
ne sont appelées que lorsqu'un chemin de coffre est fourni explicitement (CLI
`sb perimes --coffre`), jamais par la collecte.
"""
import glob
import os
import re

from . import commun


def _frontmatter(texte):
    m = re.match(r"---\n(.*?)\n---", texte.replace("\r\n", "\n"), re.S)
    res = {}
    for l in (m.group(1).splitlines() if m else []):
        if ":" in l:
            k, v = l.split(":", 1)
            v = v.strip()
            if v.startswith("["):
                v = [x.strip().strip('"\'') for x in v.strip("[]").split(",") if x.strip()]
            res[k.strip()] = v
    return res


def projets(coffre):
    v2 = os.path.isfile(os.path.join(coffre, "VERSION-COFFRE.md"))
    res = {}
    for f in glob.glob(os.path.join(coffre, "Projets", "*", "Etat.md")):
        pid = os.path.basename(os.path.dirname(f))
        if v2 and pid.casefold().startswith("pro-"):
            continue
        texte = open(f, encoding="utf-8").read()
        fm = _frontmatter(texte)
        titre = re.search(r"^# (.+)$", texte, re.M)
        res[pid] = {"id": pid, "titre": titre.group(1) if titre else pid, "statut": fm.get("statut", "?"),
                    "maj": fm.get("maj", "?"), "chemins": fm.get("chemins") or [], "sources": fm.get("sources") or [], "todo": fm.get("todo") or []}
    return res


def rattacher(s, projs):
    """Projet dont un chemin est le plus long préfixe du répertoire de la session."""
    meilleur, lg = None, -1
    for p in projs.values():
        for c in p["chemins"]:
            if commun.sous(s.get("cwd"), c) and len(commun.norm(c)) > lg:
                meilleur, lg = p["id"], len(commun.norm(c))
    return meilleur


_DATE = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")


def date_citee_max(chemin, maint):
    try:
        texte = open(chemin, encoding="utf-8", errors="replace").read()
    except OSError:
        return None
    jour = commun.iso(maint)[:10]
    dates = [d for d in ("-".join(m) for m in _DATE.findall(texte)) if d <= jour]
    return max(dates) if dates else None


def perimes(projs, maint, ecart_jours=3):
    """Sources d'un projet dont la date la plus récente citée retarde de plus de N jours sur la plus récente."""
    res = []
    for p in projs.values():
        if p["maj"][:10] < commun.iso(maint - 7 * 86400)[:10]:
            res.append({"projet": p["id"], "source": "Etat.md", "date": p["maj"][:10], "reference": "fiche non revue depuis 7 jours"})
        dates = {src: date_citee_max(src, maint) for src in p["sources"]}
        connues = [d for d in dates.values() if d]
        if len(connues) < 2:
            continue
        ref = max(connues)
        for src, d in dates.items():
            if d and (commun.depuis_iso(ref) - commun.depuis_iso(d)) / 86400 > ecart_jours:
                res.append({"projet": p["id"], "source": src, "date": d, "reference": ref})
    return res
