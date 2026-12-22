# -*- coding: utf-8 -*-
"""Contrôle de conformité OLA HOLDING du 31 août 2026.

Trois constats fermés ici : l'assiette du VPS (article 193), l'arrondi de
l'ITS, et l'écriture comptable qui créditait au personnel un montant que
personne ne recevait.
"""
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestConformite(BeninPayrollCommon):

    def setUp(self):
        super().setUp()
        self.company.write({'bj_its_deduct_cnss': True,
                            'bj_its_allowance_rate': 0.0,
                            'bj_vps_rate': 4.0,
                            'bj_cnss_employee_rate': 3.6})

    # -- 3.1 : article 193 --------------------------------------------
    def test_the_vps_shares_the_its_base(self):
        """Le VPS était calculé sur le brut, l'ITS sur le brut moins CNSS."""
        slip = self._new_payslip()
        base_cot = slip._bj_base_cotisable()
        self.assertAlmostEqual(
            slip._bj_vps_amount(base_cot),
            slip._bj_its_base(base_cot) * 0.04, places=2)

    def test_the_two_bases_move_together(self):
        """Décocher la déduction CNSS doit déplacer les deux, pas un seul."""
        slip = self._new_payslip()
        base_cot = slip._bj_base_cotisable()
        self.company.bj_its_deduct_cnss = False
        self.assertAlmostEqual(slip._bj_vps_amount(base_cot),
                               base_cot * 0.04, places=2)
        self.assertAlmostEqual(slip._bj_its_base(base_cot), base_cot, places=2)

    def test_an_exempt_employee_owes_no_vps(self):
        self.employee.bj_vps_exempt_until = '2030-12-31'
        slip = self._new_payslip()
        self.assertEqual(slip._bj_vps_amount(), 0.0)

    # -- 3.2 : l'arrondi ----------------------------------------------
    def test_the_its_is_no_longer_rounded_to_the_ten(self):
        """115 680 donne 5 568 au barème ; on retenait 5 570."""
        montant = self.company._bj_compute_its(115680.0)
        self.assertAlmostEqual(montant, 5568.0, places=2)
        slip = self._new_payslip()
        slip.compute_sheet()
        self.assertEqual(slip.its_tax_amount, round(slip.its_tax_amount),
                         "L'ITS doit tomber au franc, sans arrondi supérieur.")

    # -- écriture comptable -------------------------------------------
    def _configured_run(self):
        run = self.env['hr.payslip.run'].create({
            'name': "Lot comptable",
            'date_start': '2026-08-01', 'date_end': '2026-08-31',
        })
        slip = self._new_payslip(date_from='2026-08-01', date_to='2026-08-31')
        slip.payslip_run_id = run
        slip.compute_sheet()
        return run, slip

    def test_the_entry_credits_the_net_actually_paid(self):
        run, slip = self._configured_run()
        net = run._slip_amount(run.slip_ids, ('NET',))
        brut = run._slip_amount(run.slip_ids, ('GROSS',))
        cnss = -run._slip_amount(run.slip_ids, ('CNSS_S',))
        its = -run._slip_amount(run.slip_ids, ('ITS',))
        srtb = -run._slip_amount(run.slip_ids, ('SRTB',))
        self.assertAlmostEqual(net, brut - cnss - its - srtb, places=2,
                               msg="Sans autre retenue, le net doit se retrouver "
                                   "par soustraction — sinon l'écriture ment.")

    def test_an_unaccounted_deduction_blocks_the_entry(self):
        """Mieux vaut refuser que créditer 422 d'un montant jamais versé."""
        run, slip = self._configured_run()
        slip.avance_salaire = 25000.0
        slip.compute_sheet()
        with self.assertRaises(UserError):
            run.action_generate_accounting_entry()
