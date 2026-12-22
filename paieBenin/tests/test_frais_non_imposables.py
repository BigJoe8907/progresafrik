# -*- coding: utf-8 -*-
"""Frais de mission et de déplacement : versés avec le net, hors CNSS et ITS."""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestFraisNonImposables(BeninPayrollCommon):

    def _ligne(self, slip, code):
        return sum(slip.line_ids.filtered(lambda l: l.code == code).mapped('total'))

    def test_les_deux_regles_existent_et_restent_actives(self):
        """Le nettoyage des règles ne doit pas les prendre pour des étrangères."""
        self.env['hr.payslip']._cleanup_benin_rules()
        for xmlid in ('paieBenin.hr_salary_rule_frais_mission',
                      'paieBenin.hr_salary_rule_frais_deplacement'):
            regle = self.env.ref(xmlid)
            self.assertTrue(regle.active, xmlid)
            self.assertEqual(regle.category_id.code, 'ALW_NI')

    def test_ni_brut_ni_cnss_ni_its_ne_bougent(self):
        sans = self._new_payslip()
        avec = self._new_payslip(bj_frais_mission=20000.0, bj_frais_deplacement=10000.0)
        self.assertAlmostEqual(avec._bj_brut_imposable(), sans._bj_brut_imposable(), places=2)
        self.assertAlmostEqual(avec._bj_cnss_employee_amount(),
                               sans._bj_cnss_employee_amount(), places=2)
        self.assertAlmostEqual(avec.its_tax_amount, sans.its_tax_amount, places=2)

    def test_le_net_augmente_exactement_des_frais(self):
        sans = self._new_payslip()
        avec = self._new_payslip(bj_frais_mission=20000.0, bj_frais_deplacement=10000.0)
        (sans | avec).compute_sheet()
        self.assertEqual(self._ligne(avec, 'FRAIS_MISSION'), 20000.0)
        self.assertEqual(self._ligne(avec, 'FRAIS_DEPL'), 10000.0)
        self.assertEqual(self._ligne(avec, 'GROSS'), self._ligne(sans, 'GROSS'),
                         "Les frais ne doivent pas entrer dans le brut imposable.")
        self.assertAlmostEqual(self._ligne(avec, 'NET') - self._ligne(sans, 'NET'),
                               30000.0, places=0)

    def test_le_montant_recurrent_de_la_fiche_est_repris(self):
        self.employee.write({'bj_frais_deplacement': 15000.0})
        slip = self._new_payslip()
        self.assertEqual(slip.bj_frais_deplacement, 15000.0)
        self.assertEqual(slip.bj_frais_mission, 0.0)

    def test_le_bulletin_imprime_les_range_a_part(self):
        slip = self._new_payslip(bj_frais_mission=20000.0)
        slip.compute_sheet()
        data = slip._bj_report_data()
        nom = self.env.ref('paieBenin.hr_salary_rule_frais_mission').name
        self.assertNotIn(nom, [l['name'] for l in data['sections']['remuneration']],
                         "Listés avec la rémunération, ils sembleraient compris dans le brut.")
        self.assertEqual([l['name'] for l in data['sections']['non_imposables']], [nom])
        self.assertEqual(data['sections']['non_imposables'][0]['gain'], 20000.0)
        totaux = data['totals']
        self.assertEqual(totaux['non_imposables'], 20000.0)
        self.assertAlmostEqual(totaux['net_avant_retenues'],
                               totaux['gross'] - totaux['retenues'] + 20000.0, places=2)
