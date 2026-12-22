# -*- coding: utf-8 -*-
"""Appariement des lignes d'un fichier d'éléments variables.

Une prime attribuée au mauvais salarié ne se voit pas : le total du lot est
juste. C'est la raison d'être de ces tests.
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestPayrollImport(BeninPayrollCommon):

    def setUp(self):
        super().setUp()
        self.run = self.env['hr.payslip.run'].create({
            'name': "Lot d'import",
            'date_start': '2026-01-01', 'date_end': '2026-01-31',
        })
        self.wizard = self.env['benin.payroll.import.wizard'].new({
            'payslip_run_id': self.run.id,
        })

    def _slip_for(self, name, matricule=False):
        employee = self.env['hr.employee'].create({
            'name': name,
            'company_id': self.company.id,
            'registration_number': matricule,
        })
        slip = self._new_payslip(employee=employee)
        slip.payslip_run_id = self.run
        return slip

    def test_matricule_wins_over_the_name(self):
        cible = self._slip_for("ADAMOU Ibrahim", matricule="EMP007")
        self._slip_for("ADAM Koffi", matricule="EMP008")
        self.assertEqual(self.wizard._find_slip("EMP007"), cible)

    def test_a_shorter_name_no_longer_captures_a_longer_one(self):
        """« ADAM » ne doit pas emporter la prime d'ADAMOU."""
        adam = self._slip_for("ADAM Koffi")
        self._slip_for("ADAMOU Ibrahim")
        self.assertEqual(self.wizard._find_slip("ADAM Koffi"), adam)

    def test_accents_and_case_do_not_block_the_match(self):
        cible = self._slip_for("HOUÉDANOU Célestine")
        self.assertEqual(self.wizard._find_slip("houedanou celestine"), cible)

    def test_two_homonyms_are_rejected_rather_than_guessed(self):
        self._slip_for("DOSSOU Jean")
        self._slip_for("DOSSOU Jean")
        self.assertFalse(self.wizard._find_slip("DOSSOU Jean"))

    def test_an_ambiguous_fragment_is_rejected(self):
        self._slip_for("KOFFI Marc")
        self._slip_for("KOFFI Paul")
        self.assertFalse(self.wizard._find_slip("KOFFI"))

    def test_an_unambiguous_fragment_still_matches(self):
        cible = self._slip_for("SOGLO Bernadette")
        self._slip_for("KOFFI Marc")
        self.assertEqual(self.wizard._find_slip("SOGLO"), cible)

    def test_a_confirmed_payslip_is_out_of_reach(self):
        """On n'écrit pas d'éléments variables sur un bulletin déjà validé."""
        slip = self._slip_for("AGBODJI Rachelle")
        slip.state = 'paid' if 'paid' in dict(
            slip._fields['state'].selection) else 'done'
        self.assertFalse(self.wizard._find_slip("AGBODJI Rachelle"))
