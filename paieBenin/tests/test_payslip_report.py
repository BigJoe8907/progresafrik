# -*- coding: utf-8 -*-
"""Données d'impression du bulletin.

Le PDF n'est pas rendu ici : on vérifie que les chiffres qu'il affiche
sont ceux du bulletin, ce qui est le seul point où une divergence
silencieuse est possible.
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestPayslipReport(BeninPayrollCommon):

    def test_printed_its_base_matches_the_tax(self):
        """La base ITS imprimée est celle qui a produit la retenue.

        Le rapport recalculait « brut − CNSS » de son côté, sans
        l'abattement forfaitaire. Avec un abattement à 10 %, le bulletin
        affichait une base de 444 011 en face d'un impôt calculé sur
        399 610 : les deux se contredisaient sur le document, sans que
        rien ne le signale.
        """
        slip = self._new_payslip()
        data = slip._bj_report_data()

        expected = slip._bj_its_base()
        self.assertAlmostEqual(data['its_base'], expected, places=2)
        self.assertAlmostEqual(
            self.company._bj_compute_its(data['its_base']),
            slip.its_tax_amount, delta=10.0,
            msg="La base imprimée ne redonne pas l'impôt du bulletin.")

    def test_its_base_follows_the_allowance(self):
        """Changer l'abattement change la base imprimée."""
        slip = self._new_payslip()
        with_allowance = slip._bj_report_data()['its_base']

        self.company.bj_its_allowance_rate = 0.0
        slip.invalidate_recordset()
        without = slip._bj_report_data()['its_base']

        self.assertGreater(without, with_allowance)

    def test_report_data_is_complete(self):
        """Le template n'appelle qu'une méthode : elle doit tout fournir."""
        data = self._new_payslip()._bj_report_data()
        for key in ('totals', 'sections', 'its_base', 'hours', 'ytd',
                    'leaves', 'payment_mode', 'version'):
            self.assertIn(key, data)
        for bloc in ('remuneration', 'cnss', 'impots', 'retenues'):
            self.assertIn(bloc, data['sections'])

    def test_overtime_appears_with_hours_and_rate(self):
        """Une tranche d'heures sup s'imprime avec ses heures et sa majoration."""
        slip = self._new_payslip()
        wet = self.env.ref('paieBenin.work_entry_type_bj_hs_12')
        self.env['hr.payslip.worked_days'].create({
            'payslip_id': slip.id,
            'name': wet.name,
            'work_entry_type_id': wet.id,
            'number_of_hours': 10.0,
            'number_of_days': 1.25,
        })
        slip.invalidate_recordset()

        self.assertEqual(slip._bj_report_data()['hours']['overtime_hours'], 10.0)
        unit, rate = slip._bj_overtime_display('HS_12')
        self.assertAlmostEqual(rate, 112.0, places=2)
        self.assertAlmostEqual(unit, (200000.0 / 173.33) * 1.12, places=2)

    def test_version_info_never_breaks_printing(self):
        """Un contrat incomplet ne doit pas empêcher le bulletin de sortir."""
        info = self._new_payslip()._bj_version_info()
        for key in ('date_start', 'contract_type', 'calendar'):
            self.assertIn(key, info)

    def test_bank_account_never_breaks_printing(self):
        """Le compte bancaire ne doit pas faire échouer le rendu du PDF.

        Le template lisait `employee.bank_account_id`, qui n'existe plus en
        Odoo 19 : le champ est devenu `bank_account_ids` /
        `primary_bank_account_id`. L'AttributeError remontait jusqu'à QWeb
        et aucun bulletin ne s'imprimait.
        """
        slip = self._new_payslip()
        self.assertNotIn('bank_account_id', self.employee._fields)
        self.assertIsInstance(slip._bj_bank_account_label(), str)
        self.assertEqual(slip._bj_report_data()['bank_account'], "")

    def test_template_reads_no_field_directly_on_the_bank_account(self):
        """Le libellé bancaire vient de Python, jamais du template."""
        import os
        path = os.path.join(os.path.dirname(__file__), '..', 'report',
                            'payslip_template.xml')
        with open(path, encoding='utf-8') as handle:
            template = handle.read()
        self.assertNotIn('bank_account_id', template)

    def test_employee_label_carries_the_civility(self):
        """« M. Koffi ADJOVI » : la civilité précède le nom."""
        self.employee.bj_civility = 'm'
        slip = self._new_payslip()
        self.assertTrue(
            slip._bj_report_data()['employee_label'].startswith('M. '))

    def test_employee_label_without_civility(self):
        """Sans civilité renseignée, le nom seul, sans espace parasite."""
        self.employee.bj_civility = False
        label = self._new_payslip()._bj_report_data()['employee_label']
        self.assertEqual(label, self.employee.name)

    def test_seniority_is_expressed_in_years_and_months(self):
        """L'ancienneté accompagne la date d'entrée, comme sur la maquette."""
        slip = self._new_payslip()
        label = slip._bj_seniority_label()
        self.assertIsInstance(label, str)
        if label:
            self.assertIn('ancienneté', label)

    def test_agreement_falls_back_to_the_structure(self):
        """Sans convention saisie, on imprime le nom de la structure."""
        self.company.bj_collective_agreement = False
        slip = self._new_payslip()
        self.assertEqual(slip._bj_collective_agreement(), self.structure.name)

        self.company.bj_collective_agreement = "Convention générale — Bénin"
        self.assertEqual(
            slip._bj_collective_agreement(), "Convention générale — Bénin")

    def test_hours_match_the_basic_salary_line(self):
        """Le décompte part des 173,33 h que rémunère le salaire de base.

        Il reprenait les heures du calendrier Odoo (168 h pour un mois de
        21 jours) alors que la ligne « Salaire de Base » porte 173,33 :
        deux décomptes contradictoires sur le même bulletin.
        """
        slip = self._new_payslip()
        hours = slip._bj_report_data()['hours']
        self.assertAlmostEqual(hours['normal'], 173.33, places=2)
        self.assertAlmostEqual(hours['total_hours'], 173.33, places=2)

    def test_overtime_adds_to_the_hours_total(self):
        slip = self._new_payslip()
        wet = self.env.ref('paieBenin.work_entry_type_bj_hs_12')
        self.env['hr.payslip.worked_days'].create({
            'payslip_id': slip.id, 'name': wet.name,
            'work_entry_type_id': wet.id,
            'number_of_hours': 8.0, 'number_of_days': 1.0,
        })
        slip.invalidate_recordset()
        hours = slip._bj_report_data()['hours']
        self.assertAlmostEqual(hours['total_hours'], 181.33, places=2)
        self.assertEqual(len(hours['overtime']), 1)

    def test_ytd_hours_use_the_same_definition(self):
        """Le cumul annuel somme les mêmes heures que celles imprimées."""
        slip = self._new_payslip()
        data = slip._bj_report_data()
        self.assertAlmostEqual(
            data['ytd']['hours'], data['hours']['total_hours'], places=2)

    def test_net_imposable_is_not_the_tax_base(self):
        """R7 : deux notions distinctes dès qu'un abattement s'applique.

        Le net imposable — base cotisable moins CNSS salariale — sert à la
        déclaration annuelle des salaires. La base de l'ITS lui applique en
        plus l'abattement forfaitaire.
        """
        self.company.bj_its_allowance_rate = 10.0
        slip = self._new_payslip()
        totals = slip._bj_report_data()['totals']
        self.assertGreater(totals['net_imposable'], totals['base_its'])
        self.assertAlmostEqual(
            totals['base_its'], totals['net_imposable'] * 0.90, places=2)

    def test_the_two_merge_without_allowance(self):
        self.company.bj_its_allowance_rate = 0.0
        slip = self._new_payslip()
        totals = slip._bj_report_data()['totals']
        self.assertAlmostEqual(
            totals['base_its'], totals['net_imposable'], places=2)

    def test_unit_rate_is_not_rounded_to_the_currency(self):
        """R14e : base × quantité doit redonner le montant.

        `line.amount` est arrondi à la précision du franc CFA — 692 au lieu
        de 692,32 — et 692 × 173,33 ne redonnait pas le brut.
        """
        self.employee.salaire_base_categoriel = 120000.0
        slip = self._new_payslip()
        slip.compute_sheet()
        basic = slip.line_ids.filtered(lambda l: l.code == 'BASIC')[:1]
        if not basic:
            self.skipTest("La ligne BASIC n'a pas été produite.")
        vals = slip._bj_line_vals(basic)
        self.assertAlmostEqual(vals['base'] * basic.quantity, basic.total, places=1)

    def test_quantity_of_one_is_not_printed(self):
        """R14c : une quantité de 1 en face d'une cotisation n'apprend rien."""
        slip = self._new_payslip()
        slip.compute_sheet()
        cnss = slip.line_ids.filtered(lambda l: l.code == 'CNSS_S')[:1]
        if cnss:
            self.assertEqual(slip._bj_line_vals(cnss)['quantity'], 0.0)
