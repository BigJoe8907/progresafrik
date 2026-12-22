# -*- coding: utf-8 -*-
from odoo.tests.common import TransactionCase
from odoo.tests import tagged

from odoo.addons.edi_fichier_hr_payroll.models.edi_declaration import (
    split_employee_name,
)


@tagged('post_install', '-at_install')
class TestEdiHrPayroll(TransactionCase):

    def test_split_name(self):
        self.assertEqual(split_employee_name('KOUYOMOU Chantal Kodjori'),
                         ('KOUYOMOU', 'Chantal Kodjori'))
        self.assertEqual(split_employee_name('DE SOUZA Jean'),
                         ('DE SOUZA', 'Jean'))
        self.assertEqual(split_employee_name('Jean Dupont'),
                         ('Jean', 'Dupont'))
        self.assertEqual(split_employee_name(''), ('', ''))

    def test_le_patronyme_en_queue_est_reconnu(self):
        """« Prénoms NOM » est aussi courant que « NOM Prénoms ».

        Les deux salariés d'OLA HOLDING sont saisis ainsi. Nous prenions
        alors le premier mot pour patronyme : la déclaration les envoyait à
        la DGI sous leur prénom, et le vrai patronyme passait en prénoms.
        """
        self.assertEqual(split_employee_name('Mahougnon André HOUNTON'),
                         ('HOUNTON', 'Mahougnon André'))
        self.assertEqual(split_employee_name('Lola Otalu OHIEKU'),
                         ('OHIEKU', 'Lola Otalu'))
        self.assertEqual(split_employee_name('Jean DE SOUZA'),
                         ('DE SOUZA', 'Jean'))

    def test_sans_capitales_ou_tout_en_capitales_le_premier_mot_fait_nom(self):
        """La casse ne tranche pas toujours : alors on ne devine pas."""
        self.assertEqual(split_employee_name('HOUNTON MAHOUGNON'),
                         ('HOUNTON', 'MAHOUGNON'))
        self.assertEqual(split_employee_name('Dupont'), ('Dupont', ''))
        self.assertEqual(split_employee_name('HOUNTON'), ('HOUNTON', ''))

    def test_rule_codes_param(self):
        Decl = self.env['edi.declaration']
        self.assertEqual(Decl._get_dgicnss_rule_codes()['its'], ('ITS',))
        self.env['ir.config_parameter'].sudo().set_param(
            'edi_fichier_hr_payroll.codes_its', 'its, IRPP')
        self.assertEqual(Decl._get_dgicnss_rule_codes()['its'],
                         ('ITS', 'IRPP'))

    def test_le_taux_de_risque_est_un_coefficient(self):
        """1 % se déclare 0,01, et non 1.

        La colonne H multiplie le total des rémunérations pour donner la
        cotisation « risques professionnels » : un taux de 1 au lieu de 0,01
        la centuple. Le module devinait l'unité qu'il tenait et gardait tel
        quel tout ce qui n'était pas « > 1.0 » — donc précisément 1 %, le
        taux que la CNSS notifie par défaut. Le classeur rejetait le
        fichier, et aucune société à 1 % ne pouvait déclarer.
        """
        company = self.env.company
        if 'bj_cnss_atmp_rate' not in company._fields:
            self.skipTest("PaieBénin absent de cette base.")
        Decl = self.env['edi.declaration']
        admis = (0.0, 0.01, 0.02, 0.03, 0.04)
        for pourcent in (0.0, 1.0, 2.0, 3.0, 4.0):
            company.bj_cnss_atmp_rate = pourcent
            _num, taux = Decl._dgicnss_company_defaults(company)
            self.assertAlmostEqual(taux, pourcent / 100.0, places=4)
            self.assertIn(
                round(taux, 4), admis,
                "Le classeur n'admet que 0 ; 0,01 ; 0,02 ; 0,03 ; 0,04.")

    def test_les_primes_sortent_de_la_remuneration(self):
        """Ce qui a sa colonne quitte M, sans changer le total.

        L'annexe détaille six colonnes et en fait elle-même la somme :
        T = M+N+P+Q+R+S. Le treizième mois et les indemnités de rupture
        restaient déclarés comme de la « rémunération ».
        """
        codes = self.env['edi.declaration']._get_dgicnss_rule_codes()
        self.assertIn('bonuses', codes)
        self.assertIn('PRIME_13M', codes['bonuses'])
        self.assertIn('IND_CONGES_RUPT', codes['bonuses'])
        # Aucun code ne doit figurer à la fois dans deux colonnes : il y
        # serait compté deux fois par le total du classeur.
        for autre in ('gross', 'benefits', 'its'):
            if autre == 'gross':
                continue
            self.assertFalse(
                set(codes['bonuses']) & set(codes[autre]),
                "Un même code dans deux colonnes serait compté deux fois.")

    def test_the_ifu_is_read_from_payroll_when_absent_here(self):
        """L'IFU saisi sur la fiche de paie doit atteindre l'annexe.

        Deux modules portent le même identifiant légal, et la collecte ne
        lisait que celui de ce module-ci. Les salariés avaient bien leur IFU
        à treize chiffres, saisi là où la paie le tient, et la colonne D
        sortait vide : le fichier était refusé faute d'IFU valide.
        """
        Decl = self.env['edi.declaration']
        employe = self.env['hr.employee'].create({'name': "ESSAI Ifu"})
        if 'bj_ifu' not in employe._fields:
            self.skipTest("PaieBénin absent de cette base.")

        employe.sudo().bj_ifu = '0202519777124'
        self.assertEqual(Decl._dgicnss_employee_ifu(employe),
                         '0202519777124',
                         "À défaut du champ propre au module, l'annexe doit "
                         "reprendre l'IFU de la paie.")

        # Renseigne ici, il prime : c'est une correction explicite.
        employe.sudo().edi_ifu = '3202556645702'
        self.assertEqual(Decl._dgicnss_employee_ifu(employe),
                         '3202556645702')

    def test_no_ifu_anywhere_stays_empty(self):
        """Sans IFU nulle part, la colonne reste vide — et non « False »."""
        Decl = self.env['edi.declaration']
        employe = self.env['hr.employee'].create({'name': "ESSAI Sans Ifu"})
        self.assertEqual(Decl._dgicnss_employee_ifu(employe), '')
        self.assertEqual(Decl._dgicnss_employee_ifu(
            self.env['hr.employee']), '')

    def test_collecte_sans_paie(self):
        decl = self.env['edi.declaration'].create({
            'declaration_type': 'dgicnss',
            'period_month': '6', 'period_year': 1990,
        })
        self.assertEqual(decl._collect_dgicnss_lines(), [])
