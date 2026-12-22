# -*- coding: utf-8 -*-
"""Ouverture automatique des droits à congés, à partir du contrat."""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestLeaveRights(BeninPayrollCommon):

    def setUp(self):
        super().setUp()
        if 'hr.leave.allocation' not in self.env:
            self.skipTest("hr_holidays n'est pas installé.")
        self.leave_type = self.env['hr.leave.type'].create({
            'name': "Congé payé (test)",
            'requires_allocation': 'yes',
            'time_type': 'leave',
        })
        self.company.bj_paid_leave_type_id = self.leave_type
        plan_vals = {'name': 'Accumulation Congés (2 j/mois)'}
        Plan = self.env['hr.leave.accrual.plan']
        if 'time_off_type_id' in Plan._fields:
            plan_vals['time_off_type_id'] = self.leave_type.id
        self.plan = Plan.create(plan_vals)

    def _allocations(self, employee=None):
        return self.env['hr.leave.allocation'].with_context(
            active_test=False).search([
                ('employee_id', '=', (employee or self.employee).id),
                ('holiday_status_id', '=', self.leave_type.id)])

    def test_creating_a_payslip_opens_the_rights(self):
        """C'est la création qui ouvre les droits, pas le recalcul.

        En Odoo 19 `line_ids` est un champ calculé et stocké : `compute_sheet`
        ne s'exécute que sur un recalcul manuel, jamais à la génération d'un
        lot. Un crochet posé là ne se déclenchait pas.
        """
        self.assertFalse(self._allocations())
        self._new_payslip()
        self.assertTrue(self._allocations(),
                        "La création du bulletin doit ouvrir les droits.")

    def test_the_leave_block_is_printed_even_without_rights(self):
        """Un solde à zéro s'imprime ; un bloc absent n'apprend rien."""
        self.company.bj_paid_leave_type_id = self.leave_type
        slip = self._new_payslip()
        self._allocations().unlink()
        leaves = slip._bj_leaves()
        self.assertTrue(leaves['imprime'])
        self.assertFalse(leaves['ouverts'])
        self.assertEqual(leaves['acquis_periode'], 0.0,
                         "Sans allocation, aucun droit mensuel ne doit être annoncé.")

    def test_a_second_run_creates_nothing_more(self):
        """La méthode doit être sans effet au second passage."""
        self._new_payslip()
        avant = len(self._allocations())
        self._new_payslip()
        self.assertEqual(len(self._allocations()), avant)

    def test_an_existing_allocation_is_left_alone(self):
        """On ne touche pas à ce que la RH a saisi à la main."""
        manuelle = self.env['hr.leave.allocation'].create({
            'name': "Saisie manuelle",
            'employee_id': self.employee.id,
            'holiday_status_id': self.leave_type.id,
            'number_of_days': 30.0,
        })
        self._new_payslip()
        self.assertEqual(self._allocations(), manuelle)
        self.assertEqual(manuelle.number_of_days, 30.0)

    def test_the_rights_start_at_the_contract_date(self):
        allocation = self.company._bj_open_leave_rights(self.employee)
        if not allocation:
            self.skipTest("Aucune allocation créée sur cette base.")
        self.assertEqual(allocation.date_from,
                         self.company._bj_contract_start(self.employee))

    def test_without_a_designated_type_nothing_happens(self):
        self.company.bj_paid_leave_type_id = False
        self._new_payslip()
        self.assertFalse(self._allocations())

    def test_a_broken_leave_setup_never_blocks_the_payroll(self):
        """Une paie ne doit pas échouer sur la configuration des congés."""
        self.company.bj_paid_leave_type_id = self.leave_type
        self.plan.unlink()
        slip = self._new_payslip()
        slip.compute_sheet()
        self.assertTrue(slip.line_ids, "Le bulletin doit être calculé malgré tout.")
