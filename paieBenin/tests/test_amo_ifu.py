# -*- coding: utf-8 -*-
"""IFU du salarié, assurance maladie obligatoire, jours CNSS et contrôle
préalable à la déclaration DGI-CNSS."""
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestAmoIfu(BeninPayrollCommon):

    def _line(self, slip, code):
        return sum(slip.line_ids.filtered(lambda l: l.code == code).mapped('total'))

    # -- IFU ------------------------------------------------------------
    def test_a_valid_ifu_has_thirteen_digits(self):
        self.employee.bj_ifu = '1201234567890'
        self.employee.bj_ifu = False

    def test_a_malformed_ifu_is_refused(self):
        for valeur in ('120123456789', '12012345678901', '1201 234567890', '12O1234567890'):
            with self.subTest(ifu=valeur), self.assertRaises(ValidationError):
                self.employee.bj_ifu = valeur
                self.employee.flush_recordset(['bj_ifu'])

    # -- Assurance maladie ---------------------------------------------
    def test_the_employer_rate_cannot_fall_below_eighty(self):
        with self.assertRaises(ValidationError):
            self.company.bj_amo_employer_rate = 79.0
        with self.assertRaises(ValidationError):
            self.company.bj_amo_employer_rate = 100.5
        self.company.bj_amo_employer_rate = 100.0

    def test_the_premium_is_copied_from_the_employee(self):
        self.employee.bj_amo_premium = 10000.0
        slip = self._new_payslip()
        self.assertEqual(slip.bj_amo_premium, 10000.0)

    def test_the_premium_is_split_and_reduces_the_net(self):
        self.company.bj_amo_employer_rate = 80.0
        sans = self._new_payslip()
        sans.compute_sheet()
        avec = self._new_payslip(bj_amo_premium=10000.0)
        avec.compute_sheet()
        self.assertAlmostEqual(self._line(avec, 'AMO_P'), 8000.0, places=2)
        self.assertAlmostEqual(self._line(avec, 'AMO_S'), -2000.0, places=2)
        self.assertAlmostEqual(self._line(sans, 'NET') - self._line(avec, 'NET'),
                               2000.0, places=2,
                               msg="Seule la part salariale diminue le net.")
        self.assertAlmostEqual(self._line(sans, 'ITS'), self._line(avec, 'ITS'),
                               places=2)

    def test_both_shares_add_up_to_the_premium(self):
        self.company.bj_amo_employer_rate = 85.0
        slip = self._new_payslip(bj_amo_premium=10001.0)
        self.assertEqual(slip._bj_amo_employer_amount()
                         + slip._bj_amo_employee_amount(), 10001.0)

    def test_full_employer_coverage_withholds_nothing(self):
        self.company.bj_amo_employer_rate = 100.0
        slip = self._new_payslip(bj_amo_premium=10000.0)
        slip.compute_sheet()
        self.assertEqual(self._line(slip, 'AMO_S'), 0.0)
        self.assertAlmostEqual(self._line(slip, 'AMO_P'), 10000.0, places=2)

    def test_the_insurer_accounts(self):
        comptes = self.company._BJ_RULE_ACCOUNTS
        self.assertEqual(comptes['AMO_P'], ('668500', '433300'))
        self.assertEqual(comptes['AMO_S'], ('433300', '422000'))
        self.assertIn('AMO_S', self.company._BJ_NEGATIVE_RULES)

    # -- Jours CNSS -----------------------------------------------------
    def test_a_month_without_work_entries_counts_thirty_days(self):
        slip = self._new_payslip()
        slip.worked_days_line_ids = False
        self.assertEqual(slip._bj_cnss_days(), (30.0, 0.0))

    def test_a_shared_work_entry_type_is_reported(self):
        LeaveType = self.env['hr.leave.type']
        if 'work_entry_type_id' not in LeaveType._fields:
            self.skipTest("hr_work_entry_holidays absent.")
        prestation = self.env['hr.work.entry.type'].create(
            {'name': "Prestation partagée", 'code': 'BJ_TEST_SHARED'})
        for nom in ("Congé test A", "Congé test B"):
            LeaveType.create({'name': nom, 'work_entry_type_id': prestation.id,
                              'company_id': self.company.id})
        warnings = " ".join(self.company._bj_leave_mapping_warnings())
        self.assertIn("Prestation partagée", warnings)

    # -- Déclaration ----------------------------------------------------
    def test_a_missing_ifu_blocks_the_declaration(self):
        self.employee.bj_ifu = False
        run = self.env['hr.payslip.run'].create({
            'name': "Lot déclaration",
            'date_start': '2026-08-01', 'date_end': '2026-08-31',
        })
        slip = self._new_payslip(date_from='2026-08-01', date_to='2026-08-31')
        slip.payslip_run_id = run
        erreurs = " ".join(run._bj_declaration_errors())
        self.assertIn(self.employee.name, erreurs)
        with self.assertRaises(UserError):
            run.action_bj_check_declaration()
