# -*- coding: utf-8 -*-
"""Décompte des congés payés imprimé sur le bulletin.

Les quatre lignes du bloc doivent s'additionner sous les yeux du salarié :
un solde qui ne vaut pas acquis − pris se lit comme une erreur de calcul,
même quand chaque chiffre pris isolément est défendable.
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestLeaves(BeninPayrollCommon):

    def setUp(self):
        super().setUp()
        if 'hr.leave.type' not in self.env:
            self.skipTest("hr_holidays n'est pas installé.")
        self.leave_type = self.env['hr.leave.type'].create({
            'name': "Congé payé (test)",
            'requires_allocation': 'yes',
            'time_type': 'leave',
        })
        self.company.bj_paid_leave_type_id = self.leave_type
        self.slip = self._new_payslip()

    def _allocate(self, days, date_from):
        allocation = self.env['hr.leave.allocation'].create({
            'name': "Droits %s" % date_from,
            'employee_id': self.employee.id,
            'holiday_status_id': self.leave_type.id,
            'number_of_days': days,
            'date_from': date_from,
        })
        allocation.action_approve() if hasattr(allocation, 'action_approve') \
            else allocation.write({'state': 'validate'})
        return allocation

    def test_without_a_designated_type_the_block_stays_at_zero(self):
        """Mieux vaut quatre zéros qu'un solde inventé."""
        self.company.bj_paid_leave_type_id = False
        leaves = self.slip._bj_leaves()
        self.assertEqual(
            (leaves['acquis'], leaves['pris'], leaves['solde']), (0.0, 0.0, 0.0))

    def test_allocations_of_previous_years_count_in_the_balance(self):
        """Le report à nouveau fait partie du droit : on ne l'efface pas."""
        self._allocate(24, '2024-01-01')
        self._allocate(24, '2025-01-01')
        self._allocate(2, '2026-01-01')
        self.assertEqual(self.slip._bj_leaves()['acquis'], 50.0)

    def test_a_future_allocation_is_not_counted_yet(self):
        self._allocate(24, '2026-01-01')
        self._allocate(24, '2027-01-01')
        self.assertEqual(self.slip._bj_leaves()['acquis'], 24.0)

    def test_the_balance_equals_what_the_payslip_prints(self):
        """acquis − pris, sans fenêtre différente d'un membre à l'autre."""
        self._allocate(24, '2025-01-01')
        leaves = self.slip._bj_leaves()
        self.assertAlmostEqual(
            leaves['solde'], leaves['acquis'] - leaves['pris'], places=2)

    def test_the_monthly_right_comes_from_the_settings(self):
        self.company.bj_leave_days_per_month = 2.0
        self.assertEqual(self.slip._bj_leaves()['acquis_periode'], 2.0)
