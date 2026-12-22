# -*- coding: utf-8 -*-
"""En-tête du bulletin imprimé : identification et adresse du salarié."""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestPayslipHeader(BeninPayrollCommon):

    def setUp(self):
        super().setUp()
        self.slip = self._new_payslip()

    def _set_address(self, **values):
        champs = {k: v for k, v in values.items()
                  if k in self.employee._fields}
        self.employee.write(champs)
        return champs

    def test_the_address_reads_as_three_lines(self):
        if 'private_street' not in self.employee._fields:
            self.skipTest("Cette version d'Odoo ne porte pas private_street.")
        benin = self.env.ref('base.bj', raise_if_not_found=False)
        self._set_address(private_street="Maison ABLO, rue 12.045",
                          private_street2="Quartier Fidjrossè-Kpota",
                          private_zip="01 BP 1234", private_city="Cotonou",
                          private_country_id=benin.id if benin else False)
        lignes = self.slip._bj_employee_address()
        self.assertEqual(lignes[0], "Maison ABLO, rue 12.045")
        self.assertEqual(lignes[1], "Quartier Fidjrossè-Kpota")
        self.assertIn("01 BP 1234", lignes[2])
        self.assertIn("Cotonou", lignes[2])
        if benin:
            self.assertIn(benin.name, lignes[2])

    def test_an_empty_address_returns_nothing_at_all(self):
        """Pas de ligne vide, pas de message : le bloc s'arrête au nom."""
        if 'private_street' not in self.employee._fields:
            self.skipTest("Cette version d'Odoo ne porte pas private_street.")
        self._set_address(private_street=False, private_street2=False,
                          private_zip=False, private_city=False,
                          private_country_id=False)
        self.assertEqual(self.slip._bj_employee_address(), [])

    def test_a_partial_address_keeps_only_what_is_filled(self):
        if 'private_street' not in self.employee._fields:
            self.skipTest("Cette version d'Odoo ne porte pas private_street.")
        self._set_address(private_street=False, private_street2=False,
                          private_zip=False, private_city="Cotonou",
                          private_country_id=False)
        self.assertEqual(self.slip._bj_employee_address(), ["Cotonou"])

    def test_the_work_address_is_never_used_as_a_fallback(self):
        """Imprimer l'adresse du siège sous « Salarié » serait un faux."""
        if 'private_street' not in self.employee._fields:
            self.skipTest("Cette version d'Odoo ne porte pas private_street.")
        self.company.partner_id.write({'street': "Lot 1152 Parcelle D",
                                       'city': "Cotonou"})
        self._set_address(private_street=False, private_street2=False,
                          private_zip=False, private_city=False,
                          private_country_id=False)
        self.assertNotIn("Lot 1152 Parcelle D",
                         " ".join(self.slip._bj_employee_address()))

    def test_the_report_no_longer_carries_a_bank_account(self):
        """Le compte bancaire ne figure plus sur le bulletin."""
        data = self.slip._bj_report_data()
        self.assertNotIn('bank_account', data)
        self.assertIn('address', data)

    def test_the_agreement_is_never_the_payroll_structure(self):
        """« Structure Salariale » n'est pas une convention collective.

        Le repli imprimait le nom de la structure de paie sous la mention
        « Convention » : un objet de paramétrage s'y présentait comme une
        source de droit, et le lecteur du bulletin ne pouvait pas faire la
        différence.
        """
        self.company.bj_collective_agreement = False
        self.assertEqual(self.slip._bj_collective_agreement(), "",
                         "Sans convention renseignée, la mention ne "
                         "s'imprime pas.")
        self.company.bj_collective_agreement = "Commerce de gros"
        self.assertEqual(self.slip._bj_collective_agreement(),
                         "Commerce de gros")

    def test_the_certificate_category_comes_from_the_employee(self):
        """La catégorie du certificat vient de la classification du salarié.

        Elle atteste une catégorie au sens de la convention collective : ni
        la structure de paie, ni son type, ni le poste ne la déterminent, et
        aucun ne sert de repli. Non renseignée, elle ne s'imprime pas.
        """
        employe = self.employee
        employe.bj_qualification = False
        data = employe._bj_certificat_data()
        self.assertEqual(data['categorie'], '',
                         "Mieux vaut un certificat qui se taît qu'un "
                         "certificat qui atteste une catégorie inventée.")
        employe.bj_qualification = "Agent de maîtrise, catégorie E"
        data = employe._bj_certificat_data()
        self.assertEqual(data['categorie'], "Agent de maîtrise, catégorie E")
        self.assertTrue(data['reference'].startswith('CT-'),
                        "Le certificat porte sa propre référence.")

    def test_the_qualification_reaches_the_report(self):
        self.employee.bj_qualification = "Agent de maîtrise — catégorie E, échelon 2"
        self.assertEqual(self.slip.employee_id.bj_qualification,
                         "Agent de maîtrise — catégorie E, échelon 2")

    def test_employees_without_an_address_are_flagged_on_the_run(self):
        if 'private_street' not in self.employee._fields:
            self.skipTest("Cette version d'Odoo ne porte pas private_street.")
        run = self.env['hr.payslip.run'].create({
            'name': "Lot d'en-tête",
            'date_start': '2026-01-01', 'date_end': '2026-01-31',
        })
        self.slip.payslip_run_id = run
        self._set_address(private_street=False, private_street2=False,
                          private_zip=False, private_city=False,
                          private_country_id=False)
        messages = " ".join(run._bj_employee_warnings(run.slip_ids))
        self.assertIn("sans adresse", messages)
