# -*- coding: utf-8 -*-
"""Calculs purs (sans ORM) du plan de tresorerie.

Isoles ici pour etre testes a l'identique des cas du cahier des charges
(« Ventes du lundi » : 610, 720, 680, 950, 700, 690, 300, 710 milliers
-> 685 000 F CFA, puis 822 000 F CFA avec +20 %).
"""
from datetime import timedelta


def lundi(jour):
    """Lundi de la semaine (lundi -> dimanche) contenant ``jour``."""
    return jour - timedelta(days=jour.weekday())


def observations_comparables(jour, ventes_par_jour, exclus, nb_obs=8,
                             semaines_max=26, debut_semaine_courante=None):
    """Retient les ``nb_obs`` dernieres observations du meme jour de semaine.

    * seules les semaines completes comptent : on part de la semaine qui
      precede ``debut_semaine_courante`` (lundi de la semaine en cours) ;
    * une date de ``exclus`` (fermeture, date atypique) est ecartee et on
      remonte dans l'historique pour la remplacer ;
    * un jour sans aucune vente est traite comme une fermeture non declaree
      et ecarte de la meme facon ;
    * on ne remonte pas au-dela de ``semaines_max`` semaines.

    Retourne la liste ``[(date, montant), ...]`` du plus recent au plus
    ancien (au plus ``nb_obs`` elements).
    """
    if debut_semaine_courante is None:
        debut_semaine_courante = lundi(jour)
    # Meme jour de semaine, dans la derniere semaine complete.
    candidat = debut_semaine_courante - timedelta(days=7) + timedelta(
        days=jour.weekday())
    limite = debut_semaine_courante - timedelta(weeks=semaines_max)
    retenues = []
    while candidat >= limite and len(retenues) < nb_obs:
        montant = ventes_par_jour.get(candidat, 0.0)
        if candidat not in exclus and montant > 0:
            retenues.append((candidat, montant))
        candidat -= timedelta(days=7)
    return retenues


def moyenne_reduite(valeurs):
    """Moyenne apres retrait du minimum et du maximum.

    Avec moins de trois valeurs, il n'y a rien a retirer : moyenne simple.
    Retourne ``(moyenne, valeurs_retenues, valeurs_retirees)``.
    """
    valeurs = list(valeurs)
    if not valeurs:
        return 0.0, [], []
    if len(valeurs) < 3:
        return sum(valeurs) / len(valeurs), valeurs, []
    triees = sorted(valeurs)
    retirees = [triees[0], triees[-1]]
    retenues = triees[1:-1]
    return sum(retenues) / len(retenues), retenues, retirees


def prevision_jour(valeurs, coefficient=1.0):
    """Prevision d'encaissement d'un jour : moyenne reduite x coefficient."""
    moyenne, retenues, retirees = moyenne_reduite(valeurs)
    return moyenne * coefficient, moyenne, retenues, retirees


def ventiler(montant, parts):
    """Repartit ``montant`` selon ``parts`` ({cle: poids}).

    Le dernier element absorbe l'arrondi pour que la somme soit exacte.
    """
    total = sum(parts.values())
    if not total or not montant:
        return {}
    cles = sorted(parts, key=lambda c: (-parts[c], str(c)))
    resultat = {}
    reste = montant
    for cle in cles[:-1]:
        valeur = round(montant * parts[cle] / total)
        resultat[cle] = valeur
        reste -= valeur
    resultat[cles[-1]] = reste
    return resultat


def imputer_avances(lignes):
    """Impute les montants non lettres de sens contraire, partenaire par
    partenaire, sur les echeances les plus anciennes.

    ``lignes`` : liste de dicts ``{'cle', 'partenaire', 'montant',
    'echeance'}`` ou ``montant`` est positif pour une dette/creance a
    regler et negatif pour une avance, un avoir ou un reglement non lettre.

    Retourne ``(restes, avances_utilisees)`` : ``restes`` = {cle: montant
    restant a prevoir (>= 0)}, ``avances_utilisees`` = {partenaire: montant
    impute}. Evite de deduire deux fois ce qui l'a deja ete.
    """
    par_partenaire = {}
    for ligne in lignes:
        par_partenaire.setdefault(ligne['partenaire'], []).append(ligne)
    restes = {}
    avances_utilisees = {}
    for partenaire, groupe in par_partenaire.items():
        avance = -sum(l['montant'] for l in groupe if l['montant'] < 0)
        dues = sorted((l for l in groupe if l['montant'] > 0),
                      key=lambda l: (l['echeance'], str(l['cle'])))
        utilise = 0.0
        for ligne in dues:
            imputation = min(avance, ligne['montant'])
            avance -= imputation
            utilise += imputation
            restes[ligne['cle']] = ligne['montant'] - imputation
        if utilise:
            avances_utilisees[partenaire] = utilise
    return restes, avances_utilisees


def avances_restantes(lignes, avances_utilisees):
    """Part des avances non imputee sur des echeances, par partenaire.

    ``lignes`` et ``avances_utilisees`` : comme pour ``imputer_avances``.
    Retourne ``{partenaire: montant > 0}`` : ce qui reste a imputer sur
    d'autres engagements (commandes non facturees).
    """
    totaux = {}
    for ligne in lignes:
        if ligne['montant'] < 0:
            totaux[ligne['partenaire']] = \
                totaux.get(ligne['partenaire'], 0.0) - ligne['montant']
    restes = {}
    for partenaire, total in totaux.items():
        reste = total - avances_utilisees.get(partenaire, 0.0)
        if reste >= 0.5:
            restes[partenaire] = reste
    return restes
