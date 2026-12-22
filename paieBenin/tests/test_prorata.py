# -*- coding: utf-8 -*-
"""Prorata d'entrée et de sortie en cours de mois.

Le piège que ces tests verrouillent : une correction portée sur la seule
ligne « Salaire de Base » laisse le brut, la CNSS et l'ITS calculés sur le
salaire mensuel entier. Le prorata doit traverser toute la chaîne — et ne
jamais toucher un bulletin déjà établi.
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestProrata(BeninPayrollCommon):

    def _fixer_embauche(self, valeur):
        """Pose la date d'embauche là où la version d'Odoo la porte."""
        version = False
        for fname in ('version_id', 'contract_id'):
            if fname in self.employee._fields and self.employee[fname]:
                version = self.employee[fname]
                break
        if not version:
            self.skipTest("Aucune version de contrat sur cette base.")
        for fname in ('contract_date_start', 'date_start', 'date_version'):
            if fname in version._fields:
                version[fname] = valeur
                return version
        self.skipTest("Aucun champ de date de contrat exploitable.")

    def _mars(self, **values):
        return self._new_payslip(date_from='2026-03-01', date_to='2026-03-31', **values)

    # -- Mois complet ---------------------------------------------------
    def test_a_full_month_is_paid_in_full(self):
        slip = self._new_payslip()
        slip.compute_sheet()
        self.assertEqual(slip.bj_prorata_ratio, 1.0)
        self.assertAlmostEqual(slip._bj_base_salary_paye(), 200000.0, places=2)
        self.assertFalse(slip.bj_prorata_label,
                         "Un mois complet n'affiche aucun prorata.")

    # -- Entrée en cours de mois ----------------------------------------
    def test_a_mid_month_hire_prorates_the_whole_chain(self):
        """Le prorata descend jusqu'à la CNSS et à l'impôt."""
        self._fixer_embauche('2026-03-15')
        self.company.bj_prorata_basis = 'calendar'
        slip = self._mars()
        slip.compute_sheet()

        # Les montants sont arrondis au franc à la source : c'est ce qui
        # fait concorder la ligne, le brut et l'écriture comptable.
        attendu = round(200000.0 * 17.0 / 31.0)
        self.assertAlmostEqual(slip.bj_prorata_ratio, 17.0 / 31.0, places=6)
        self.assertAlmostEqual(slip._bj_base_salary_paye(), attendu, places=2)
        self.assertAlmostEqual(slip._bj_brut_imposable(), attendu, places=2)
        self.assertAlmostEqual(slip._bj_cnss_employee_amount(), attendu * 0.036, places=2)
        self.assertIn("17", slip.bj_prorata_label)
        self.assertIn("15/03", slip.bj_prorata_label,
                      "Le libellé porte la période réellement rémunérée.")
        self.assertEqual(slip.bj_prorata_date_from.strftime("%d/%m/%Y"), "15/03/2026",
                         "Le jour d'embauche est inclus dans les jours payés.")

        base_line = sum(slip.line_ids.filtered(lambda l: l.code == 'BASIC').mapped('total'))
        self.assertAlmostEqual(base_line, attendu, places=2,
                               msg="La ligne du bulletin doit porter le montant proratisé.")

    def test_the_thirtieths_basis_is_a_setting(self):
        self._fixer_embauche('2026-03-15')
        self.company.bj_prorata_basis = 'thirty'
        slip = self._mars()
        slip.compute_sheet()
        self.assertAlmostEqual(slip.bj_prorata_ratio, 17.0 / 30.0, places=6)
        self.assertAlmostEqual(slip._bj_base_salary_paye(), round(200000.0 * 17.0 / 30.0), places=2)

    # -- Sortie en cours de mois ----------------------------------------
    def test_a_mid_month_departure_is_prorated_too(self):
        version = self._fixer_embauche('2020-01-01')
        pose = False
        for fname in ('contract_date_end', 'date_end'):
            if fname in version._fields:
                version[fname] = '2026-03-12'
                pose = True
                break
        if not pose:
            self.skipTest("Aucun champ de fin de contrat exploitable.")
        self.company.bj_prorata_basis = 'calendar'
        slip = self._mars()
        slip.compute_sheet()
        self.assertAlmostEqual(slip.bj_prorata_ratio, 12.0 / 31.0, places=6)

    # -- Primes ---------------------------------------------------------
    def test_fixed_allowances_follow_the_setting(self):
        self._fixer_embauche('2026-03-15')
        self.company.write({'bj_prorata_basis': 'calendar', 'bj_prorata_primes': True})
        slip = self._mars(prime_transport=31000.0)
        slip.compute_sheet()
        self.assertAlmostEqual(slip._bj_prime_payee('prime_transport'),
                               round(31000.0 * 17.0 / 31.0), places=2)

        self.company.bj_prorata_primes = False
        self.assertAlmostEqual(slip._bj_prime_payee('prime_transport'), 31000.0, places=2)

    # -- Bulletins déjà établis -----------------------------------------
    def test_a_validated_payslip_keeps_its_prorata(self):
        """Une mise à jour ne doit pas rouvrir un bulletin payé."""
        slip = self._new_payslip()
        slip.compute_sheet()
        slip.bj_prorata_ratio = 1.0
        slip.state = 'paid'
        self._fixer_embauche('2026-01-20')
        slip._bj_refresh_prorata()
        self.assertEqual(slip.bj_prorata_ratio, 1.0,
                         "Le prorata d'un bulletin définitif est figé.")

    # -- 13ème mois -----------------------------------------------------
    def test_a_thirteenth_month_run_leaves_the_monthly_prorata_alone(self):
        """Deux prorata sur un bulletin, et chacun le sien.

        La gratification se proratise sur les MOIS de présence de l'année
        civile ; le salaire du même bulletin continue de se proratiser sur
        les JOURS du mois. Le prorata du bulletin empruntait autrefois son
        canal à la gratification — il affichait alors « 0,0457 » pour un
        salarié présent la moitié de mars. Le détail de la gratification est
        verrouillé dans test_13m.py.
        """
        self.company.bj_prorata_basis = 'calendar'
        self._fixer_embauche('2026-03-15')
        run = self.env['hr.payslip.run'].create({
            'name': "Paie de mars", 'date_start': '2026-03-01',
            'date_end': '2026-03-31', 'is_13th_month': True,
        })
        slip = self._mars()
        slip.payslip_run_id = run
        slip.compute_sheet()
        # Embauché le 15/03 : le salaire de mars vaut 17/31 du mois.
        self.assertAlmostEqual(slip.bj_prorata_ratio, 17.0 / 31.0, places=4,
                               msg="Le prorata du bulletin doit rester celui "
                                   "du mois : la gratification a le sien.")
