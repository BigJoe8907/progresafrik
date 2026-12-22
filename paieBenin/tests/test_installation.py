# -*- coding: utf-8 -*-
"""Ce que l'installation doit laisser en place sur une base neuve."""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestInstallation(BeninPayrollCommon):

    def test_le_type_employe_designe_la_structure_beninoise(self):
        """Sans elle, un bulletin saisi à la main naissait sans structure."""
        type_benin = self.env.ref('paieBenin.structure_type_benin')
        self.assertEqual(type_benin.default_struct_id, self.structure)

    def test_un_bulletin_saisi_a_la_main_prend_la_structure(self):
        bulletin = self.env['hr.payslip'].create({
            'name': 'Bulletin sans structure saisie',
            'employee_id': self.employee.id,
            'version_id': self.employee.version_id.id,
            'date_from': '2026-01-01', 'date_to': '2026-01-31',
        })
        self.assertEqual(bulletin.struct_id, self.structure)

    def test_le_compte_standard_remplace_un_sous_compte_absent(self):
        """Le plan béninois standard s'arrête à 447200 : l'ITS s'y impute."""
        Compte = self.env['account.account']
        if Compte.search([('code', '=', '447210'), ('company_ids', 'in', self.company.ids)]):
            self.skipTest("Ce plan porte le sous-compte 447210.")
        standard = Compte.search([('code', '=', '447200'), ('company_ids', 'in', self.company.ids)],
                                 limit=1) or Compte.create({
            'code': '447200', 'name': "Impôts sur salaires",
            'account_type': 'liability_current', 'company_ids': [(4, self.company.id)]})
        self.assertEqual(self.company._bj_find_account('447210'), standard)

    def test_aucun_compte_n_est_invente(self):
        self.assertFalse(self.company._bj_find_account('999999'))
