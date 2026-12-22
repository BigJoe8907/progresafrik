# -*- coding: utf-8 -*-
"""La gratification prend sa règle, et sa règle doit prendre son compte.

Le treizième mois est devenu une ligne du bulletin du mois. Il ne se loge
donc plus dans la ligne de base, et la charge ne se redresse plus après coup
sur l'écriture : une règle de paie dédiée, PRIME_13M, la porte au 661200.

Reste que cette règle arrive vide. Les comptes d'une règle béninoise ne sont
pas posés par le fichier de données — ils dépendent de la société, et la
table des codes SYSCOHADA ne s'applique qu'au clic, depuis les réglages.
Sans cette migration, la première paie de décembre partirait avec une ligne
de gratification sans compte de charge, et l'écriture serait à reprendre à
la main.

On ne rejoue PAS la configuration complète pour autant. Elle parcourt toutes
les règles béninoises, et ces bases portent trois sociétés dont les plans
ont été adaptés : une mise à jour n'a pas à repasser sur des comptes que
personne ne lui a demandé de revoir. Seule la règle nouvelle est servie.

Une société qui n'a pas ces comptes dans son plan est laissée telle quelle
et signalée : un compte absent ne s'invente pas, et le bouton des réglages
reste là pour le poser à la main.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

CODE_REGLE = 'PRIME_13M'
COMPTE_CHARGE = '661200'    # Gratification : charge de personnel distincte
COMPTE_TIERS = '422000'     # Personnel, rémunérations dues


def migrate(cr, version):
    if not version:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    structure = env.ref('paieBenin.hr_payroll_structure_benin',
                        raise_if_not_found=False)
    if not structure:
        _logger.warning(
            "Structure de paie béninoise introuvable : compte de la règle "
            "%s non posé.", CODE_REGLE)
        return

    regle = env['hr.salary.rule'].with_context(active_test=False).search(
        [('struct_id', '=', structure.id), ('code', '=', CODE_REGLE)], limit=1)
    if not regle:
        _logger.warning(
            "Règle %s introuvable dans la structure béninoise : son compte "
            "n'a pas été posé.", CODE_REGLE)
        return

    servies, sans_compte = 0, []
    for societe in env['res.company'].search([]):
        # Le plan SYSCOHADA ne vaut que pour le Bénin : ailleurs, 661200
        # désigne autre chose, et imputer à l'aveugle serait pire que ne
        # rien faire.
        if societe.country_id and societe.country_id.code != 'BJ':
            continue
        charge = societe._bj_find_account(COMPTE_CHARGE)
        tiers = societe._bj_find_account(COMPTE_TIERS)
        if not (charge and tiers):
            sans_compte.append(societe.display_name)
            continue

        # `account_debit` et `account_credit` dépendent de la société : sans
        # ce contexte, on écrirait le réglage d'une autre.
        regle_societe = regle.with_company(societe)
        valeurs = {}
        if not regle_societe.account_debit:
            valeurs['account_debit'] = charge.id
        if not regle_societe.account_credit:
            valeurs['account_credit'] = tiers.id
        if valeurs:
            regle_societe.write(valeurs)
            servies += 1

    _logger.info(
        "Treizième mois : compte de charge %s posé sur la règle %s pour %d "
        "société(s). La gratification part désormais par sa propre règle, et "
        "non plus par redressement de l'écriture après validation.",
        COMPTE_CHARGE, CODE_REGLE, servies)
    for nom in sans_compte:
        _logger.warning(
            "Société %s : les comptes %s ou %s sont absents de son plan. La "
            "ligne de treizième mois restera sans compte jusqu'à ce qu'il "
            "soit renseigné depuis les réglages de paie.",
            nom, COMPTE_CHARGE, COMPTE_TIERS)
