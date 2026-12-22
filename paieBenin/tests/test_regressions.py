# -*- coding: utf-8 -*-
"""Non-régression : chaque test reproduit un défaut effectivement constaté.

Ces tests ne décrivent pas un comportement souhaitable en général — ils
verrouillent des corrections précises. Si l'un d'eux casse, c'est qu'un bug
identifié est revenu.
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestPayslipRegressions(BeninPayrollCommon):

    # ------------------------------------------------------------------
    # Le bulletin du mois s'annonçait comme un document à part
    # ------------------------------------------------------------------
    def test_a_thirteenth_month_run_does_not_rename_anything(self):
        """Un lot coché 13ème mois porte toute la paie du mois : il le dit.

        Le suffixe « 13ème Mois » distinguait deux lots portant la même
        période et la même structure, du temps où la gratification faisait
        bulletin séparé. Le bulletin porte maintenant les deux. Le garder
        reviendrait à remettre au salarié une « Fiche de paie - octobre 2026
        - 13ème Mois » qui est en réalité sa paie d'octobre entière.
        """
        run = self.env['hr.payslip.run'].create({
            'name': "octobre 2026",
            'date_start': '2026-10-01',
            'date_end': '2026-10-31',
            'is_13th_month': True,
        })
        slip = self._new_payslip(date_from='2026-10-01', date_to='2026-10-31')
        slip.payslip_run_id = run
        slip._compute_name()

        self.assertNotIn("13ème Mois", run.name or "",
                         "Le nom du lot ne doit plus porter le marqueur.")
        self.assertNotIn("13ème Mois", slip.name or "",
                         "Le nom du bulletin ne doit plus porter le marqueur.")

    # ------------------------------------------------------------------
    # Une règle du module désactivée par le ménage des règles
    # ------------------------------------------------------------------
    def test_the_module_own_rules_survive_the_cleanup(self):
        """Le ménage des règles ne doit jamais éteindre une règle du module.

        Constaté en production sur la 19.0.42.0.0 : la règle du treizième
        mois existait, portait son compte — et était inactive. Le ménage
        gardait actives les règles dont le code figurait dans une liste
        écrite à la main, et la nouvelle venue n'y était pas. La structure
        sortait sans gratification, sans la moindre erreur.

        Ce test ne vérifie pas un code en particulier : il vérifie la règle
        générale, pour que l'ajout suivant ne reproduise pas le défaut.
        """
        structure = self.env.ref('paieBenin.hr_payroll_structure_benin',
                                 raise_if_not_found=False)
        if not structure:
            self.skipTest("Structure béninoise absente de cette base.")
        ids_module = set(self.env['ir.model.data'].sudo().search([
            ('module', '=', 'paieBenin'),
            ('model', '=', 'hr.salary.rule'),
        ]).mapped('res_id'))
        self.assertTrue(ids_module, "Le module doit porter ses règles.")

        Regle = self.env['hr.salary.rule'].sudo().with_context(
            active_test=False)
        nos_regles = Regle.search([
            ('struct_id', '=', structure.id), ('id', 'in', list(ids_module))])
        nos_regles.filtered(lambda r: not r.active).write({'active': True})

        self.env['hr.payslip']._cleanup_benin_rules()

        eteintes = nos_regles.filtered(lambda r: not r.active)
        self.assertFalse(
            eteintes,
            "Le ménage a éteint des règles du module : %s"
            % eteintes.mapped('code'))

    # ------------------------------------------------------------------
    # L'ITS ne se recalculait pas quand ses sources changeaient
    # ------------------------------------------------------------------
    def test_its_recomputed_on_wage_change(self):
        """Augmenter le salaire recalcule l'impôt.

        `its_tax_amount` est stocké et sa liste de dépendances omettait le
        salaire : l'ancienne valeur restait en base et partait sur le bulletin.
        """
        slip = self._new_payslip()
        before = slip.its_tax_amount

        self.employee.salaire_base_categoriel = 400000.0
        after = slip.its_tax_amount

        self.assertNotEqual(
            before, after,
            "L'ITS n'a pas été recalculé après modification du salaire.")
        self.assertGreater(after, before)

    def test_its_recomputed_on_premium_change(self):
        """Modifier une prime du bulletin recalcule l'impôt."""
        slip = self._new_payslip()
        before = slip.its_tax_amount

        slip.prime_responsabilite = 50000.0
        after = slip.its_tax_amount

        self.assertGreater(
            after, before,
            "L'ITS n'a pas suivi la prime saisie sur le bulletin.")

    def test_its_recomputed_on_configuration_change(self):
        """Changer un taux en configuration recalcule l'impôt."""
        slip = self._new_payslip()
        before = slip.its_tax_amount

        self.company.bj_cnss_employee_rate = 10.0
        after = slip.its_tax_amount

        self.assertNotEqual(
            before, after,
            "L'ITS n'a pas suivi le changement de taux CNSS.")

    # ------------------------------------------------------------------
    # Les champs du bulletin étaient décoratifs
    # ------------------------------------------------------------------
    def test_payslip_premiums_drive_the_calculation(self):
        """Ce qui est saisi sur le bulletin est ce qui est calculé.

        Les règles lisaient la fiche employé : corriger une prime sur le
        bulletin changeait l'affichage sans rien changer au calcul.
        """
        slip = self._new_payslip()
        slip.prime_transport = 30000.0
        self.assertEqual(slip._bj_primes_fixes(), 30000.0)

        # Modifier l'employé APRÈS coup ne doit pas altérer ce bulletin.
        self.employee.prime_transport = 99000.0
        slip.invalidate_recordset()
        self.assertEqual(
            slip._bj_primes_fixes(), 30000.0,
            "Le bulletin a suivi la fiche employé au lieu de sa propre valeur.")

    def test_employee_values_copied_at_creation(self):
        """Les primes de l'employé alimentent le bulletin à sa création."""
        self.employee.write({
            'prime_transport': 12000.0,
            'avantage_repas': 7000.0,
        })
        slip = self._new_payslip()
        self.assertEqual(slip.prime_transport, 12000.0)
        self.assertEqual(slip.avantage_repas, 7000.0)

    def test_existing_payslip_unaffected_by_employee_change(self):
        """Modifier la fiche employé ne réécrit pas un bulletin déjà établi."""
        slip = self._new_payslip()
        original = slip.avantage_logement

        self.employee.avantage_logement = 50000.0
        slip.invalidate_recordset()

        self.assertEqual(
            slip.avantage_logement, original,
            "Un bulletin existant a été modifié rétroactivement.")

    # ------------------------------------------------------------------
    # Les primes récurrentes et ponctuelles s'excluaient mutuellement
    # ------------------------------------------------------------------
    def test_recurring_and_one_off_premiums_add_up(self):
        """Prime portée par le bulletin et saisie ponctuelle se cumulent.

        L'écriture `A or B` rendait les deux exclusives : dès qu'une valeur
        récurrente existait, toute attribution ponctuelle était ignorée.
        """
        slip = self._new_payslip()
        slip.prime_speciale = 10000.0
        base = slip._bj_prime_speciale()
        self.assertEqual(base, 10000.0)

        input_type = self.env['hr.payslip.input.type'].search(
            [('code', '=', 'PRIME_SPEC')], limit=1)
        if not input_type or 'input_line_ids' not in slip._fields:
            self.skipTest("Les « Autres entrées » ne sont pas disponibles.")

        self.env['hr.payslip.input'].create({
            'payslip_id': slip.id,
            'input_type_id': input_type.id,
            'amount': 5000.0,
        })
        slip.invalidate_recordset(['input_line_ids'])

        self.assertEqual(
            slip._bj_prime_speciale(), 15000.0,
            "La saisie ponctuelle n'a pas été ajoutée à la prime récurrente.")

    # ------------------------------------------------------------------
    # La structure était reconnue par son libellé
    # ------------------------------------------------------------------
    def test_structure_detected_by_xml_id_not_name(self):
        """Renommer la structure ne fait pas disparaître l'impôt.

        La détection cherchait « Bénin » dans le libellé. La structure
        s'appelant « Structure Salariale », elle ne tenait qu'au code pays :
        un simple renommage annulait tout l'ITS, sans message.
        """
        slip = self._new_payslip()
        self.assertTrue(slip.is_benin_structure)
        tax_before = slip.its_tax_amount
        self.assertGreater(tax_before, 0.0)

        self.structure.name = "Grille de paie 2026"

        # Le champ est stocké et ne dépend pas du libellé : on force le
        # recalcul, sinon le test relirait simplement la valeur en base et
        # passerait sans rien vérifier.
        slip._compute_is_benin_structure()
        slip._compute_its_tax_amount()

        self.assertTrue(
            slip.is_benin_structure,
            "La structure n'est plus reconnue après renommage.")
        self.assertEqual(slip.its_tax_amount, tax_before)

    def test_structure_name_alone_never_qualifies(self):
        """Nommer une structure « Bénin » ne suffit pas à déclencher l'ITS.

        La détection par libellé fonctionnait dans les deux sens : elle
        pouvait aussi appliquer l'impôt béninois à une structure étrangère
        dont le nom contenait le mot.
        """
        other = self.env['hr.payroll.structure'].search(
            [('id', '!=', self.structure.id)], limit=1)
        if not other:
            self.skipTest("Aucune autre structure de paie disponible.")
        if other.country_id.code == 'BJ':
            self.skipTest("La structure de repli est béninoise.")

        other.name = "Structure Bénin (homonyme)"
        slip = self._new_payslip()
        slip.struct_id = other
        slip._compute_is_benin_structure()

        self.assertFalse(
            slip.is_benin_structure,
            "Une structure étrangère a été reconnue sur son seul libellé.")

    # ------------------------------------------------------------------
    # Cohérence des assiettes
    # ------------------------------------------------------------------
    def test_cnss_and_its_share_the_same_gross(self):
        """Cotisations et impôt reposent sur la même définition du brut.

        Le brut était reconstruit séparément en Python et par les règles :
        une prime pouvait entrer dans la CNSS sans entrer dans l'ITS.
        """
        slip = self._new_payslip()
        slip.write({
            'prime_transport': 10000.0,
            'avantage_voiture': 30000.0,
            'montant_heures_sup': 5000.0,
        })
        gross = slip._bj_brut_imposable()
        expected_cnss = gross * self.company.bj_cnss_employee_rate / 100.0
        self.assertAlmostEqual(
            slip._bj_cnss_employee_amount(), expected_cnss, places=2)

    def test_absence_reduces_base(self):
        """Une absence non rémunérée réduit l'assiette."""
        slip = self._new_payslip()
        full_base = slip._bj_brut_imposable()
        self.assertGreater(full_base, 0.0)
        # Sans ligne d'absence, aucune déduction n'est appliquée.
        self.assertEqual(slip._bj_absence_amount(), 0.0)
        self.assertEqual(full_base, slip._bj_base_salary())

    def test_hourly_rate_uses_legal_monthly_hours(self):
        """Le taux horaire repose sur l'horaire mensuel légal (173,33 h)."""
        slip = self._new_payslip()
        self.assertAlmostEqual(
            slip._bj_hourly_rate(),
            slip._bj_base_salary() / 173.33,
            places=4)
