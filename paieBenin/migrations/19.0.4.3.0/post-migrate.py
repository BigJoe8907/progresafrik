# -*- coding: utf-8 -*-
from odoo import api, SUPERUSER_ID

# Formules finales : les 3 primes passent par des helpers partagés avec l'assiette
# ITS, pour qu'un montant ne puisse plus entrer dans le brut sans entrer dans l'impôt.
FORMULAS = {
    'PRIME_EMUL': 'result = payslip._bj_prime_emulation()',
    'PRIME_DIV': 'result = payslip._bj_primes_diverses()',
    'PRIME_SPEC': 'result = payslip._bj_prime_speciale()',
    # La double définition des règles (data_injection) pouvait laisser l'ancienneté
    # comptée deux fois : OTHER_ALW ne porte que la prime de rendement.
    'OTHER_ALW': 'result = employee.prime_rendement',
    'PRIME_ANC': 'result = employee.prime_anciennete',
}


def migrate(cr, version):
    """Réaligne les règles de salaire existantes sur la définition XML, seule source
    de vérité désormais. Nécessaire car les bases installées avant cette version ont
    pu recevoir les formules de data_injection (post_init_hook), divergentes."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    Rule = env['hr.salary.rule'].with_context(active_test=False)
    for code, formula in FORMULAS.items():
        rules = Rule.search([('code', '=', code)])
        if rules:
            rules.write({'amount_select': 'code', 'amount_python_compute': formula})
