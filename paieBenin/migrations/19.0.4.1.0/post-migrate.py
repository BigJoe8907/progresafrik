# -*- coding: utf-8 -*-
from odoo import api, SUPERUSER_ID

# Les 3 primes deviennent réglables sur la fiche employé, avec repli sur la saisie
# ponctuelle du bulletin (champ direct ou « Autres entrées ») quand l'employé est à 0.
FORMULAS = {
    'PRIME_EMUL': 'result = employee.prime_emulation or payslip.prime_emulation',
    'PRIME_DIV': "result = employee.primes_diverses or payslip._bj_input('PRIME_DIV')",
    'PRIME_SPEC': "result = employee.prime_speciale or payslip._bj_input('PRIME_SPEC')",
}


def migrate(cr, version):
    """Réaligne les règles de salaire existantes, qu'elles aient été créées par les
    données XML ou par l'injection (post_init_hook, non rejoué à l'upgrade)."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    Rule = env['hr.salary.rule'].with_context(active_test=False)
    for code, formula in FORMULAS.items():
        rules = Rule.search([('code', '=', code)])
        if rules:
            rules.write({'amount_select': 'code', 'amount_python_compute': formula})
