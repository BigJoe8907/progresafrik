# -*- coding: utf-8 -*-
"""Migration vers 19.0.5.0.0.

Deux changements de fond appliqués dans cette version :

1. Le barème ITS et les taux de cotisation quittent le code source pour la
   fiche société. Chaque société reçoit ici le barème béninois par défaut.

2. Les primes, avantages et frais médicaux du bulletin deviennent la source
   du calcul, alors que les règles lisaient jusqu'ici la fiche employé. Les
   bulletins en brouillon doivent donc recevoir les valeurs de leur employé,
   faute de quoi leur recalcul produirait des montants nuls.

   Les bulletins déjà validés ou payés ne sont volontairement PAS touchés :
   ils reflètent des paiements réels et ne doivent pas bouger.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

# Champs du bulletin à initialiser depuis la fiche employé.
_FIELDS = (
    'prime_transport', 'prime_logement', 'prime_rendement',
    'prime_anciennete', 'prime_responsabilite', 'prime_caisse',
    'avantage_logement', 'avantage_repas', 'avantage_vehicule',
    'avantage_moto', 'avantage_voiture',
    'prime_emulation', 'prime_speciale', 'primes_diverses', 'frais_medicaux',
)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})

    # 1. Barème ITS par société
    companies = env['res.company'].sudo().search([])
    companies._bj_ensure_its_brackets()
    _logger.info("Barème ITS initialisé pour %d société(s).", len(companies))

    # 2. Report des valeurs employé vers les bulletins non verrouillés
    Payslip = env['hr.payslip'].sudo()
    available = [f for f in _FIELDS if f in Payslip._fields]
    slips = Payslip.search([('state', 'in', ('draft', 'verify'))])
    migrated = 0
    for slip in slips:
        employee = slip.employee_id
        if not employee:
            continue
        vals = {}
        for fname in available:
            if fname not in employee._fields:
                continue
            # On n'écrase pas une valeur déjà saisie sur le bulletin.
            if not slip[fname] and employee[fname]:
                vals[fname] = employee[fname]
        if vals:
            slip.write(vals)
            migrated += 1
    _logger.info(
        "Primes reportées sur %d bulletin(s) en brouillon (sur %d examinés). "
        "Les bulletins validés ou payés n'ont pas été modifiés.",
        migrated, len(slips))
