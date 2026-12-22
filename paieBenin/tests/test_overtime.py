# -*- coding: utf-8 -*-
"""Heures supplémentaires : valorisation depuis les prestations."""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestOvertime(BeninPayrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.type_12 = cls.env.ref('paieBenin.work_entry_type_bj_hs_12')
        cls.type_35 = cls.env.ref('paieBenin.work_entry_type_bj_hs_35')
        cls.type_nuit = cls.env.ref('paieBenin.work_entry_type_bj_hs_nuit')
        cls.type_ferie = cls.env.ref('paieBenin.work_entry_type_bj_hs_ferie')

    def _add_worked_days(self, slip, work_entry_type, hours):
        """Ajoute une ligne de jours travaillés, comme le ferait une prestation.

        Les tests portent sur la valorisation, pas sur la génération des
        prestations : on alimente directement la ligne que le bulletin reçoit.
        """
        return self.env['hr.payslip.worked_days'].create({
            'payslip_id': slip.id,
            'name': work_entry_type.name,
            'work_entry_type_id': work_entry_type.id,
            'number_of_hours': hours,
            'number_of_days': hours / 8.0,
        })

    # ------------------------------------------------------------------
    # Configuration livrée
    # ------------------------------------------------------------------
    def test_shipped_types_carry_the_legal_rates(self):
        """Chaque tranche porte sa majoration sur le type de prestation."""
        self.assertAlmostEqual(self.type_12.amount_rate, 1.12, places=2)
        self.assertAlmostEqual(self.type_35.amount_rate, 1.35, places=2)
        self.assertAlmostEqual(self.type_nuit.amount_rate, 1.50, places=2)
        self.assertAlmostEqual(self.type_ferie.amount_rate, 2.00, places=2)
        for wet in (self.type_12, self.type_35, self.type_nuit, self.type_ferie):
            with self.subTest(tranche=wet.code):
                self.assertTrue(wet.is_extra_hours)
                self.assertTrue(wet.is_work)
                self.assertFalse(wet.is_leave)

    # ------------------------------------------------------------------
    # Valorisation
    # ------------------------------------------------------------------
    def test_overtime_valued_at_majored_hourly_rate(self):
        """10 h à +12 % = 10 × (200 000 / 173,33) × 1,12."""
        slip = self._new_payslip()
        self._add_worked_days(slip, self.type_12, 10.0)
        slip.invalidate_recordset(['worked_days_line_ids'])

        expected = 10.0 * (200000.0 / 173.33) * 1.12
        self.assertAlmostEqual(slip._bj_overtime_amount(), expected, places=2)
        self.assertEqual(slip._bj_overtime_hours(), 10.0)

    def test_tranches_are_valued_independently(self):
        """Chaque tranche applique sa propre majoration."""
        slip = self._new_payslip()
        self._add_worked_days(slip, self.type_12, 8.0)
        self._add_worked_days(slip, self.type_35, 4.0)
        slip.invalidate_recordset(['worked_days_line_ids'])

        hourly = 200000.0 / 173.33
        self.assertAlmostEqual(
            slip._bj_overtime_amount('BJ_HS_12'), 8.0 * hourly * 1.12, places=2)
        self.assertAlmostEqual(
            slip._bj_overtime_amount('BJ_HS_35'), 4.0 * hourly * 1.35, places=2)
        self.assertAlmostEqual(
            slip._bj_overtime_amount(),
            8.0 * hourly * 1.12 + 4.0 * hourly * 1.35, places=2)
        self.assertEqual(slip._bj_overtime_hours(), 12.0)

    def test_unit_rate_matches_amount_per_hour(self):
        """Le prix unitaire affiché sur le bulletin × les heures = le montant."""
        slip = self._new_payslip()
        self._add_worked_days(slip, self.type_nuit, 6.0)
        slip.invalidate_recordset(['worked_days_line_ids'])

        unit = slip._bj_overtime_unit_rate('BJ_HS_NUIT')
        hours = slip._bj_overtime_hours('BJ_HS_NUIT')
        self.assertAlmostEqual(
            unit * hours, slip._bj_overtime_amount('BJ_HS_NUIT'), places=2)

    def test_rate_change_applies_without_code_change(self):
        """Modifier la majoration du type suffit : rien n'est écrit en dur."""
        slip = self._new_payslip()
        self._add_worked_days(slip, self.type_12, 10.0)
        slip.invalidate_recordset(['worked_days_line_ids'])
        before = slip._bj_overtime_amount()

        self.type_12.amount_rate = 1.25
        slip.invalidate_recordset()
        after = slip._bj_overtime_amount()

        self.assertGreater(after, before)
        self.assertAlmostEqual(after, 10.0 * (200000.0 / 173.33) * 1.25, places=2)

    def test_absences_are_not_overtime(self):
        """Une absence n'est pas une heure supplémentaire."""
        slip = self._new_payslip()
        abs_type = self.env.ref('paieBenin.worked_days_type_bj_abs')
        self._add_worked_days(slip, abs_type, 8.0)
        slip.invalidate_recordset(['worked_days_line_ids'])
        self.assertEqual(slip._bj_overtime_amount(), 0.0)

    # ------------------------------------------------------------------
    # Assiette
    # ------------------------------------------------------------------
    def test_overtime_enters_gross_and_tax_base(self):
        """Les heures sup entrent dans le brut, donc dans la CNSS et l'ITS."""
        slip = self._new_payslip()
        gross_before = slip._bj_brut_imposable()
        its_before = slip.its_tax_amount

        self._add_worked_days(slip, self.type_12, 20.0)
        slip.invalidate_recordset()

        overtime = slip._bj_overtime_amount()
        self.assertGreater(overtime, 0.0)
        self.assertAlmostEqual(
            slip._bj_brut_imposable() - gross_before, overtime, places=2)
        self.assertGreater(
            slip.its_tax_amount, its_before,
            "L'impôt n'a pas suivi les heures supplémentaires.")

    def test_lump_sum_and_counted_hours_add_up(self):
        """Le forfait manuel et les heures décomptées se cumulent."""
        slip = self._new_payslip()
        slip.montant_heures_sup = 15000.0
        self._add_worked_days(slip, self.type_12, 10.0)
        slip.invalidate_recordset()

        expected = (200000.0 + 15000.0
                    + 10.0 * (200000.0 / 173.33) * 1.12)
        self.assertAlmostEqual(slip._bj_brut_imposable(), expected, places=2)

    def test_tax_base_matches_contribution_base(self):
        """Impôt et cotisations reposent sur le même brut, heures sup comprises."""
        slip = self._new_payslip()
        self._add_worked_days(slip, self.type_35, 12.0)
        slip.invalidate_recordset()

        gross = slip._bj_brut_imposable()
        self.assertAlmostEqual(
            slip._bj_cnss_employee_amount(),
            gross * self.company.bj_cnss_employee_rate / 100.0, places=2)

    # ------------------------------------------------------------------
    # Base du taux horaire
    # ------------------------------------------------------------------
    def test_hourly_base_defaults_to_base_salary(self):
        slip = self._new_payslip()
        self.assertEqual(self.company.bj_overtime_base, 'base')
        self.assertAlmostEqual(
            slip._bj_overtime_hourly_rate(), 200000.0 / 173.33, places=4)

    def test_hourly_base_can_use_gross(self):
        """Sur le brut, les primes entrent dans le taux horaire."""
        self.company.bj_overtime_base = 'gross'
        slip = self._new_payslip()
        slip.prime_transport = 30000.0
        slip.invalidate_recordset()
        self.assertAlmostEqual(
            slip._bj_overtime_hourly_rate(), 230000.0 / 173.33, places=4)

    def test_gross_base_excludes_overtime_itself(self):
        """Le taux horaire ne se nourrit pas des heures qu'il valorise.

        Inclure les heures supplémentaires dans le brut servant de base
        rendrait la définition circulaire.
        """
        self.company.bj_overtime_base = 'gross'
        slip = self._new_payslip()
        rate_before = slip._bj_overtime_hourly_rate()

        self._add_worked_days(slip, self.type_12, 20.0)
        slip.invalidate_recordset()

        self.assertAlmostEqual(
            slip._bj_overtime_hourly_rate(), rate_before, places=4,
            msg="Le taux horaire a été gonflé par les heures supplémentaires.")


@tagged('post_install', '-at_install')
class TestOvertimeWizard(BeninPayrollCommon):
    """Saisie groupée — le cas courant est la saisie AVANT les bulletins."""

    def _wizard(self, **vals):
        return self.env['benin.overtime.entry.wizard'].create(vals)

    def test_line_date_defaults_to_today(self):
        """La saisie est quotidienne : la ligne s'ouvre sur le jour même.

        Elle se préremplissait avec le 1er du mois, hérité d'une période
        affichée en tête d'écran ; l'écran ne la porte plus.
        """
        line = self.env['benin.overtime.entry.line'].new({})
        self.assertEqual(line.date, fields.Date.context_today(line))

    def test_the_wizard_carries_no_period(self):
        """Aucune période à renseigner : seules les lignes comptent."""
        wizard_fields = self.env['benin.overtime.entry.wizard']._fields
        self.assertNotIn('date_from', wizard_fields)
        self.assertNotIn('date_to', wizard_fields)

    def test_free_date_accepted_without_a_run(self):
        """Sans lot, n'importe quelle date est acceptée."""
        wet = self.env.ref('paieBenin.work_entry_type_bj_hs_nuit')
        wizard = self._wizard({
            'line_ids': [(0, 0, {
                'employee_id': self.employee.id,
                'date': '2026-08-21',
                'work_entry_type_id': wet.id,
                'hours': 2.0,
            })],
        })
        wizard.action_apply()          # ne doit pas lever

        entry = self.env['hr.work.entry'].search([
            ('employee_id', '=', self.employee.id),
            ('work_entry_type_id', '=', wet.id)], limit=1)
        self.assertTrue(entry, "La prestation n'a pas été créée.")
        self.assertEqual(entry.duration, 2.0)

    def test_out_of_period_refused_with_a_run(self):
        """Avec un lot, une date hors de SA période reste refusée."""
        run = self.env['hr.payslip.run'].create({
            'name': 'Lot septembre 2026',
            'date_start': '2026-09-01',
            'date_end': '2026-09-30',
        })
        wizard = self._wizard({
            'payslip_run_id': run.id,
            'line_ids': [(0, 0, {
                'employee_id': self.employee.id,
                'date': '2026-08-21',
                'work_entry_type_id': self.env.ref(
                    'paieBenin.work_entry_type_bj_hs_12').id,
                'hours': 2.0,
            })],
        })
        with self.assertRaises(UserError):
            wizard.action_apply()
