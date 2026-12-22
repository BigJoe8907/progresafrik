# -*- coding: utf-8 -*-
"""Lecture deterministe des releves au format PDF texte.

Aucun appel externe : les lignes sont reconstruites a partir des coordonnees
des mots dans le PDF. Les colonnes chiffrees sont alignees a droite, ce qui
permet de distinguer Debit / Credit / Solde sans ambiguite.

Renvoie None des que le fichier ne correspond pas au gabarit : l'appelant
bascule alors sur le moteur IA.
"""
import io
import logging
import re

_logger = logging.getLogger(__name__)

try:
    import pdfplumber
except ImportError:  # pragma: no cover - dependance optionnelle
    pdfplumber = None

DATE_RE = re.compile(r"^\d{2}-[A-Z][a-z]{2}-\d{4}$")
NUM_RE = re.compile(r"^-?[\d,]+$")

MOIS = {"Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
        "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12}

# tolerance d'alignement sur le bord droit d'une colonne chiffree (en points)
TOL_COLONNE = 6.0
# ecart vertical au-dela duquel on considere qu'une nouvelle ligne commence
ECART_LIGNE = 12.0


def _to_date(txt):
    """'01-Apr-2026' -> date."""
    import datetime as dt
    jour, mois, annee = txt.split("-")
    return dt.date(int(annee), MOIS[mois], int(jour))


def _num(txt):
    return int(txt.replace(",", ""))


def _lignes_visuelles(page, depart):
    """Regroupe les mots situes sous `depart` en lignes (meme 'top' a 3pt pres)."""
    mots = [m for m in page.extract_words() if m["top"] > depart]
    lignes = []
    for mot in sorted(mots, key=lambda m: (m["top"], m["x0"])):
        if lignes and abs(mot["top"] - lignes[-1][0]) < 3:
            lignes[-1][1].append(mot)
        else:
            lignes.append([mot["top"], [mot]])
    return lignes


def _colonnes_chiffrees(pages_mots):
    """Deduit les bords droits des colonnes Debit / Credit / Solde.

    Les trois colonnes sont alignees a droite : on regroupe les bords droits
    (x1) de tous les nombres de la zone chiffree, puis on garde les trois
    groupes les plus a droite.
    """
    bords = sorted(m["x1"] for m in pages_mots
                   if NUM_RE.match(m["text"]) and m["x1"] > 320)
    if not bords:
        return None
    groupes = [[bords[0]]]
    for bord in bords[1:]:
        if bord - groupes[-1][-1] <= TOL_COLONNE:
            groupes[-1].append(bord)
        else:
            groupes.append([bord])
    # Les trois vraies colonnes sont les plus peuplees : la colonne Solde porte
    # une valeur par operation, Debit et Credit s'en partagent autant. Un
    # nombre isole tombe dans un groupe residuel qu'on ecarte ainsi.
    groupes = [g for g in groupes if len(g) >= 2]
    if len(groupes) < 3:
        return None
    retenus = sorted(sorted(groupes, key=len, reverse=True)[:3],
                     key=lambda g: g[0])
    return tuple(sum(g) / len(g) for g in retenus)  # (debit, credit, solde)


def _entete_tableau(page):
    """Position verticale de l'en-tete du tableau, ou None si absent."""
    tops = [m["top"] for m in page.extract_words()
            if m["text"].startswith("Libell")]
    return max(tops) if tops else None


def lire(contenu, nom_fichier=""):
    """Lit un releve PDF. Renvoie un dict ou None si le gabarit ne colle pas.

    Structure renvoyee :
        {'lignes': [{'date', 'date_valeur', 'libelle', 'reference',
                     'montant', 'solde'}, ...],
         'solde_initial': int}
    """
    if pdfplumber is None or not nom_fichier.lower().endswith(".pdf"):
        return None

    try:
        pdf = pdfplumber.open(io.BytesIO(contenu))
    except Exception:
        _logger.info("Fichier illisible par pdfplumber, bascule sur l'IA")
        return None

    with pdf:
        # zone utile = tout ce qui se trouve sous l'en-tete du tableau.
        # Les montants de l'en-tete (totaux, solde d'ouverture) ont leur propre
        # alignement et fausseraient la detection des colonnes.
        zones = []
        for page in pdf.pages:
            entete = _entete_tableau(page)
            if entete is None:
                continue
            zones.append((page, entete, [m for m in page.extract_words()
                                         if m["top"] > entete + 12]))
        mots_tableau = [m for _p, _e, mots in zones for m in mots]
        if len(mots_tableau) < 30:
            # PDF image ou gabarit inconnu : rien a lire sans OCR
            return None

        colonnes = _colonnes_chiffrees(mots_tableau)
        if not colonnes:
            return None
        x_debit, x_credit, x_solde = colonnes

        enregistrements = []
        for page, entete, _mots in zones:
            blocs = []
            for top, mots in _lignes_visuelles(page, entete + 12):
                texte = " ".join(m["text"] for m in mots)
                if "Afrique unie" in texte:  # pied de page
                    continue
                if blocs and top - blocs[-1][-1][0] < ECART_LIGNE:
                    blocs[-1].append((top, mots))
                else:
                    blocs.append([(top, mots)])

            for bloc in blocs:
                rec = {"date": None, "date_valeur": None, "libelle": [],
                       "reference": "", "debit": None, "credit": None,
                       "solde": None}
                for _top, mots in bloc:
                    for mot in mots:
                        txt, x0, x1 = mot["text"], mot["x0"], mot["x1"]
                        if DATE_RE.match(txt) and x0 < 80:
                            rec["date"] = txt
                        elif DATE_RE.match(txt) and x0 < 140:
                            rec["date_valeur"] = txt
                        elif NUM_RE.match(txt) and abs(x1 - x_debit) < TOL_COLONNE:
                            rec["debit"] = _num(txt)
                        elif NUM_RE.match(txt) and abs(x1 - x_credit) < TOL_COLONNE:
                            rec["credit"] = _num(txt)
                        elif NUM_RE.match(txt) and abs(x1 - x_solde) < TOL_COLONNE:
                            rec["solde"] = _num(txt)
                        elif NUM_RE.match(txt) and 270 < x0 < 320 and len(txt) >= 6:
                            rec["reference"] = txt
                        else:
                            rec["libelle"].append(txt)
                rec["libelle"] = " ".join(rec["libelle"]).strip()
                if rec["date"] and rec["solde"] is not None:
                    enregistrements.append(rec)

    if not enregistrements:
        return None

    # la premiere ligne du releve porte le solde a l'ouverture (mouvement nul)
    premier = enregistrements[0]
    solde_initial = premier["solde"]
    if (premier["debit"] or 0) == 0 and (premier["credit"] or 0) == 0:
        enregistrements = enregistrements[1:]
    if not enregistrements:
        return None

    lignes = []
    for rec in enregistrements:
        lignes.append({
            "date": _to_date(rec["date"]),
            "date_valeur": _to_date(rec["date_valeur"]) if rec["date_valeur"] else None,
            "libelle": rec["libelle"],
            "reference": rec["reference"],
            "montant": (rec["credit"] or 0) - (rec["debit"] or 0),
            "solde": rec["solde"],
        })
    return {"lignes": lignes, "solde_initial": solde_initial}
