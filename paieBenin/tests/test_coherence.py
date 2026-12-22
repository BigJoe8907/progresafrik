# -*- coding: utf-8 -*-
"""Contrôle du paramétrage.

Un bulletin peut être juste au franc près et rester inutilisable — mauvaise
devise, IFU manquant, journal d'une autre société. Ces défauts ne se voient
pas sur les montants, et une fois les bulletins générés il est trop tard :
le contrôle vit donc sur la société, là où le paramétrage se fait.
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestCoherence(BeninPayrollCommon):

    def _messages(self):
        return " ".join(self.company._bj_configuration_warnings())

    def test_missing_legal_mentions_are_reported(self):
        self.company.write({'street': False, 'city': False,
                            'vat': False, 'company_registry': False})
        msg = self._messages()
        self.assertIn("Mentions légales", msg)
        for mot in ('adresse', 'ville', 'IFU', 'RCCM'):
            self.assertIn(mot, msg)

    def test_a_complete_company_is_silent_on_that_point(self):
        self.company.write({'street': "01 BP 1234", 'city': "Cotonou",
                            'vat': "0000000000000",
                            'company_registry': "RB/COT/00 B 0000"})
        self.assertNotIn("Mentions légales", self._messages())

    def test_wrong_currency_is_reported(self):
        """Une paie béninoise en dollars devra être entièrement refaite."""
        msg = self._messages()
        if self.company.currency_id.name != 'XOF':
            self.assertIn("Devise de la société", msg)
        else:
            self.assertNotIn("Devise de la société", msg)

    def test_missing_paid_leave_type_is_reported(self):
        self.company.bj_paid_leave_type_id = False
        self.assertIn("type de congé payé", self._messages())

    def test_missing_scales_are_reported(self):
        self.company.bj_avantage_forfait_ids.unlink()
        self.assertIn("avantages en nature", self._messages())

    def test_a_journal_from_another_company_is_reported(self):
        """La comptabilisation échouerait avant même d'atteindre les comptes."""
        autre = self.env['res.company'].create({'name': 'Autre société'})
        journal = self.env['account.journal'].search(
            [('company_id', '=', autre.id), ('type', '=', 'general')], limit=1)
        if not journal:
            self.skipTest("Aucun journal disponible sur la seconde société.")
        self.company.bj_payroll_journal_id = journal
        self.assertIn("appartient à la société", self._messages())

    def test_the_settings_screen_shows_the_same_findings(self):
        self.company.write({'street': False, 'city': False})
        settings = self.env['res.config.settings'].new(
            {'company_id': self.company.id})
        settings._compute_bj_config_report()
        self.assertIn("Mentions légales", settings.bj_config_report)
        self.assertIn("alert-warning", settings.bj_config_report)

    def test_the_settings_screen_says_so_when_all_is_well(self):
        """Le silence n'est pas une réponse : l'écran confirme explicitement."""
        company = self.company
        company.write({'street': "01 BP 1234", 'city': "Cotonou",
                       'vat': "0000000000000",
                       'company_registry': "RB/COT/00 B 0000",
                       'bj_cnss_employer_number': "123456"})
        company._bj_ensure_avantage_forfaits()
        if company.currency_id.name != 'XOF' or not company.bj_its_bracket_ids \
                or not company.bj_paid_leave_type_id:
            self.skipTest("Le socle de test n'est pas un paramétrage complet.")
        settings = self.env['res.config.settings'].new(
            {'company_id': company.id})
        settings._compute_bj_config_report()
        self.assertIn("alert-success", settings.bj_config_report)

    def test_employee_warnings_count_the_gaps(self):
        run = self.env['hr.payslip.run'].create({
            'name': 'Lot de contrôle',
            'date_start': '2026-01-01', 'date_end': '2026-01-31',
        })
        slip = self._new_payslip()
        slip.payslip_run_id = run
        self.employee.write({'registration_number': False, 'ssnid': False})
        messages = " ".join(run._bj_employee_warnings(run.slip_ids))
        self.assertIn("sans matricule", messages)
        self.assertIn("sans numéro CNSS", messages)
