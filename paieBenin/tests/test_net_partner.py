# -*- coding: utf-8 -*-
"""Le salarié en tiers sur la ligne du net à payer.

Sur deux salariés, le solde du compte 422000 suffit. Sur trente-neuf, un
solde nul peut résulter d'un salaire impayé compensé par un trop-versé sur
un autre : le solde ne le dit pas. Seul le tiers porté par la ligne permet
de répondre à « qui n'a pas été payé, et de combien ».
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestNetPartner(BeninPayrollCommon):

    def setUp(self):
        super().setUp()
        self.contact = self.env['res.partner'].create({
            'name': "Contact de test", 'company_id': self.company.id})
        if 'work_contact_id' in self.employee._fields:
            self.employee.work_contact_id = self.contact
        self.compte_net = self.env['account.account'].search(
            [('code', '=', '422000')], limit=1)
        if not self.compte_net:
            self.compte_net = self.env['account.account'].create({
                'code': '422000', 'name': "Personnel, rémunération due",
                'account_type': 'liability_current',
                'company_ids': [(4, self.company.id)]})
        self.company.bj_account_net_payable_id = self.compte_net

    def test_the_contact_of_the_employee_is_found(self):
        if 'work_contact_id' not in self.employee._fields:
            self.skipTest("Cette version d'Odoo ne porte pas work_contact_id.")
        self.assertEqual(self._new_payslip()._bj_employee_partner(), self.contact)

    def test_without_a_contact_nothing_is_stamped(self):
        """Mieux vaut une ligne sans tiers qu'un tiers inventé."""
        if 'work_contact_id' not in self.employee._fields:
            self.skipTest("Cette version d'Odoo ne porte pas work_contact_id.")
        self.employee.work_contact_id = False
        slip = self._new_payslip()
        self.assertFalse(slip._bj_employee_partner())
        slip._bj_stamp_net_partner()   # ne doit rien casser

    def test_the_designated_account_is_used(self):
        self.assertEqual(self.company._bj_net_payable_account(), self.compte_net)

    def test_the_fallback_is_the_syscohada_personnel_account(self):
        """Sans réglage, on retombe sur le 422000 du plan, jamais sur autre chose."""
        self.company.bj_account_net_payable_id = False
        trouve = self.company._bj_net_payable_account()
        self.assertTrue(not trouve or trouve.code == '422000')

    def test_only_the_net_line_carries_the_employee(self):
        """Les autres lignes gardent le comportement d'Odoo."""
        if 'move_id' not in self.env['hr.payslip']._fields:
            self.skipTest("hr_payroll_account n'est pas installé.")
        charges = self.env['account.account'].search(
            [('code', '=', '661100')], limit=1) or self.env['account.account'].create({
                'code': '661100', 'name': "Salaires et commissions",
                'account_type': 'expense', 'company_ids': [(4, self.company.id)]})
        journal = self.env['account.journal'].search(
            [('type', '=', 'general'), ('company_id', '=', self.company.id)], limit=1)
        if not journal:
            self.skipTest("Aucun journal général sur la société de test.")
        slip = self._new_payslip()
        slip.move_id = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': journal.id,
            'line_ids': [
                (0, 0, {'account_id': charges.id, 'debit': 100000.0, 'credit': 0.0}),
                (0, 0, {'account_id': self.compte_net.id, 'debit': 0.0, 'credit': 100000.0}),
            ]})
        slip._bj_stamp_net_partner()
        ligne_net = slip.move_id.line_ids.filtered(
            lambda l: l.account_id == self.compte_net)
        ligne_charge = slip.move_id.line_ids.filtered(
            lambda l: l.account_id == charges)
        self.assertEqual(ligne_net.partner_id, self.contact)
        self.assertFalse(ligne_charge.partner_id,
                         "La ligne de charge ne doit pas porter le salarié.")

    def test_stamping_twice_changes_nothing(self):
        if 'move_id' not in self.env['hr.payslip']._fields:
            self.skipTest("hr_payroll_account n'est pas installé.")
        journal = self.env['account.journal'].search(
            [('type', '=', 'general'), ('company_id', '=', self.company.id)], limit=1)
        if not journal:
            self.skipTest("Aucun journal général sur la société de test.")
        slip = self._new_payslip()
        slip.move_id = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': journal.id,
            'line_ids': [(0, 0, {'account_id': self.compte_net.id,
                                 'debit': 0.0, 'credit': 0.0})]})
        slip._bj_stamp_net_partner()
        premier = slip.move_id.line_ids.partner_id
        slip._bj_stamp_net_partner()
        self.assertEqual(slip.move_id.line_ids.partner_id, premier)
