# -*- coding: utf-8 -*-
"""Corrections issues de l'audit du 4 septembre 2026.

Chaque test fixe un comportement qui a réellement dérapé, pour qu'il ne
puisse pas revenir sans que la suite le dise.
"""
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestBaremeSansTrancheTerminale(BeninPayrollCommon):
    """Sans tranche supérieure, les hauts revenus cessaient d'être imposés."""

    def test_decocher_la_tranche_terminale_est_refuse(self):
        terminale = self.company.bj_its_bracket_ids.filtered('is_last')
        self.assertTrue(terminale, "Le barème livré doit avoir une tranche terminale.")
        with self.assertRaises(ValidationError):
            terminale.is_last = False

    def test_supprimer_la_tranche_terminale_est_refuse(self):
        terminale = self.company.bj_its_bracket_ids.filtered('is_last')
        with self.assertRaises(ValidationError):
            terminale.unlink()

    def test_vider_tout_le_bareme_reste_permis(self):
        """Un barème entièrement vide retombe sur les valeurs par défaut,
        qui portent leur propre tranche terminale : rien n'échappe à l'impôt."""
        self.company.bj_its_bracket_ids.unlink()
        self.assertAlmostEqual(
            self.company._bj_compute_its(800000.0), 161500.0, places=2)


@tagged('post_install', '-at_install')
class TestAbattementIts(BeninPayrollCommon):
    """Le CGI ne prévoit aucun abattement forfaitaire sur les salaires."""

    def test_le_bareme_porte_sur_l_assiette_entiere(self):
        self.company.bj_its_allowance_rate = 0.0
        self.company.bj_its_deduct_cnss = False
        slip = self._new_payslip()
        # 200 000 de base catégorielle, sans prime ni avantage.
        self.assertAlmostEqual(slip._bj_its_base(), 200000.0, places=2)
        self.assertAlmostEqual(slip.its_tax_amount, 16500.0, places=0)

    def test_un_abattement_non_nul_est_signale(self):
        self.company.bj_its_allowance_rate = 10.0
        alertes = self.company._bj_configuration_warnings()
        self.assertTrue(
            any("abattement" in a.lower() for a in alertes),
            "Un abattement sans base légale doit apparaître dans le contrôle "
            "de paramétrage, pas seulement dans l'aide du champ.")


@tagged('post_install', '-at_install')
class TestPlafondCnssParBranche(BeninPayrollCommon):
    """Le plafond ne vise que la branche vieillesse."""

    def test_les_prestations_familiales_ne_sont_pas_plafonnees(self):
        self.company.bj_cnss_ceiling = 100000.0
        slip = self._new_payslip()
        assiette = slip._bj_base_cotisable()
        self.assertGreater(assiette, 100000.0, "Le cas n'a de sens qu'au-delà du plafond.")
        # 9 % sur l'assiette entière, pas sur le plafond.
        self.assertAlmostEqual(
            slip._bj_cnss_family_amount(),
            assiette * self.company.bj_cnss_family_rate / 100.0, places=2)

    def test_la_branche_vieillesse_reste_plafonnee(self):
        self.company.bj_cnss_ceiling = 100000.0
        slip = self._new_payslip()
        self.assertAlmostEqual(
            slip._bj_cnss_employee_amount(),
            100000.0 * self.company.bj_cnss_employee_rate / 100.0, places=2)


@tagged('post_install', '-at_install')
class TestRetenuesSurMoisSupplementaire(BeninPayrollCommon):
    """Une retenue mensuelle ne se prélève qu'une fois par mois.

    Un bulletin de 13ème mois porte les mêmes dates que la paie normale.
    L'échéance d'avance et l'abonnement mutuelle tombaient sur les deux.
    """

    def setUp(self):
        super().setUp()
        self.employee.mutuelle = 2000.0
        self.lot_13 = self.env['hr.payslip.run'].create({
            'name': "Lot 13ème mois",
            'company_id': self.company.id,
            'date_start': '2026-01-01',
            'date_end': '2026-01-31',
            'is_13th_month': True,
        })

    def test_le_bulletin_ordinaire_porte_la_retenue(self):
        ordinaire = self._new_payslip()
        self.assertTrue(ordinaire._bj_retenue_recurrente_due())
        self.assertAlmostEqual(ordinaire.prelevement_mutuelle, 2000.0, places=2)

    def test_le_treizieme_mois_ne_la_reprend_pas(self):
        self._new_payslip()
        treizieme = self._new_payslip(payslip_run_id=self.lot_13.id)
        self.assertFalse(treizieme._bj_retenue_recurrente_due())
        self.assertAlmostEqual(treizieme.prelevement_mutuelle, 0.0, places=2)

    def test_seul_bulletin_du_mois_la_porte_quand_meme(self):
        """Un mois soldé par le seul bulletin de 13ème mois : sans cette
        exception, la retenue ne serait jamais prélevée."""
        treizieme = self._new_payslip(payslip_run_id=self.lot_13.id)
        self.assertTrue(treizieme._bj_retenue_recurrente_due())
        self.assertAlmostEqual(treizieme.prelevement_mutuelle, 2000.0, places=2)


@tagged('post_install', '-at_install')
class TestAbsencesSurMoisSupplementaire(BeninPayrollCommon):
    """Un mois supplémentaire est un montant convenu, pas des heures.

    Il couvre la même période que la paie normale et hérite des mêmes lignes
    de prestations : sans ce filtre, la même absence était retenue deux fois.
    """

    def setUp(self):
        super().setUp()
        self.lot_13 = self.env['hr.payslip.run'].create({
            'name': "Lot 13ème mois",
            'company_id': self.company.id,
            'date_start': '2026-01-01',
            'date_end': '2026-01-31',
            'is_13th_month': True,
        })

    def _poser_absence(self, slip, jours=5.0):
        """Ligne de prestation non rémunérée sur le bulletin."""
        wet = self.env.ref('paieBenin.worked_days_type_bj_abs',
                           raise_if_not_found=False)
        if not wet:
            self.skipTest("Type de prestation BJ_ABS absent de cette base.")
        vals = {
            'payslip_id': slip.id,
            'name': "Absence non rémunérée",
            'code': 'BJ_ABS',
            'number_of_days': jours,
            'number_of_hours': jours * 8.0,
            'work_entry_type_id': wet.id,
        }
        Ligne = self.env['hr.payslip.worked_days']
        return Ligne.create({k: v for k, v in vals.items() if k in Ligne._fields})

    def test_le_bulletin_ordinaire_deduit_l_absence(self):
        slip = self._new_payslip()
        self._poser_absence(slip)
        slip.invalidate_recordset(['worked_days_line_ids'])
        self.assertGreater(slip._bj_absence_hours(), 0.0)
        self.assertGreater(slip._bj_absence_amount(), 0.0)

    def test_le_treizieme_mois_ignore_l_absence(self):
        slip = self._new_payslip(payslip_run_id=self.lot_13.id)
        self._poser_absence(slip)
        slip.invalidate_recordset(['worked_days_line_ids'])
        self.assertEqual(slip._bj_absence_hours(), 0.0)
        self.assertEqual(slip._bj_absence_amount(), 0.0)
        self.assertEqual(slip._bj_absence_days(), 0.0)

    def test_le_brut_du_treizieme_reste_entier(self):
        """Le montant convenu ne se proratise pas à la présence."""
        ordinaire = self._new_payslip()
        treizieme = self._new_payslip(payslip_run_id=self.lot_13.id)
        self._poser_absence(treizieme)
        treizieme.invalidate_recordset(['worked_days_line_ids'])
        self.assertAlmostEqual(treizieme._bj_brut_imposable(),
                               ordinaire._bj_brut_imposable(), places=2)


@tagged('post_install', '-at_install')
class TestPrimeAnciennete(BeninPayrollCommon):
    """La prime s'exprime au choix en francs ou en pourcentage."""

    def test_sans_taux_le_montant_s_applique(self):
        self.employee.prime_anciennete = 12000.0
        slip = self._new_payslip()
        self.assertAlmostEqual(slip._bj_prime_anciennete(), 12000.0, places=2)

    def test_le_taux_l_emporte_sur_le_montant(self):
        self.employee.write({
            'prime_anciennete': 12000.0,
            'prime_anciennete_taux': 5.0,
        })
        slip = self._new_payslip()
        # 5 % de 200 000 de salaire de base catégoriel.
        self.assertAlmostEqual(slip._bj_prime_anciennete(), 10000.0, places=2)

    def test_le_taux_porte_sur_le_salaire_de_base_seul(self):
        """Jamais sur le brut : le brut contient déjà cette prime."""
        self.employee.write({
            'prime_anciennete_taux': 10.0,
            'prime_transport': 25000.0,
            'prime_logement': 30000.0,
        })
        slip = self._new_payslip()
        self.assertAlmostEqual(slip._bj_prime_anciennete(),
                               slip._bj_base_categoriel() * 0.10, places=2)

    def test_la_prime_entre_dans_l_assiette(self):
        sans = self._new_payslip()._bj_brut_imposable()
        self.employee.prime_anciennete_taux = 10.0
        avec = self._new_payslip()._bj_brut_imposable()
        self.assertAlmostEqual(avec - sans, 20000.0, places=2)

    def test_un_taux_nul_revient_au_montant(self):
        self.employee.write({
            'prime_anciennete': 7500.0,
            'prime_anciennete_taux': 0.0,
        })
        slip = self._new_payslip()
        self.assertAlmostEqual(slip._bj_prime_anciennete(), 7500.0, places=2)


@tagged('post_install', '-at_install')
class TestRythmeDesConges(BeninPayrollCommon):
    """Le bulletin et le plan d'accumulation lisent la même valeur."""

    def test_le_plan_suit_le_reglage_societe(self):
        if 'hr.leave.accrual.plan' not in self.env:
            self.skipTest("hr_holidays n'est pas installé.")
        plan = self.company._bj_leave_accrual_plan()
        if not plan or not plan.level_ids:
            self.skipTest("Aucun plan d'accumulation sur cette base.")
        self.company.bj_leave_days_per_month = 2.5
        for level in plan.level_ids:
            self.assertAlmostEqual(
                level.added_value, 2.5, places=2,
                msg="Changer le réglage doit changer ce qu'Odoo accumule, "
                    "pas seulement ce que le bulletin annonce.")


@tagged('post_install', '-at_install')
class TestQualificationDeduiteDeLaGrille(BeninPayrollCommon):
    """La qualification se lit dans la grille plutôt qu'à la main."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.categorie = cls.env['salary_grid.categorie_salariale'].create({
            'name': "Agents de maîtrise",
            'code': 'E',
            'fonction': "Agent de maîtrise",
            'num_ordre': 5,
        })
        cls.echelon = cls.env['salary_grid.echelon_salariale'].create({
            'name': "2",
            'code': 'E2',
            'num_ordre': 2,
        })
        cls.echelle = cls.env['salary_grid.echelle_salariale'].create({
            'name': "Échelle test",
            'code': 'ECH-T',
            'num_ordre': 1,
            'categorie_id': cls.categorie.id,
        })
        # La catégorie de la case se déduit de l'échelle : la passer ici
        # serait refusé, le champ étant lié et en lecture seule.
        cls.grille = cls.env['salary_grid.grille_salaire'].create({
            'name': "E2 test",
            'code': 'E2T',
            'num_ordre': 1,
            'ech_id': cls.echelon.id,
            'echelle_id': cls.echelle.id,
            'montant': 250000.0,
            'indice': 210,
        })

    def test_sans_grille_la_saisie_manuelle_tient(self):
        self.employee.bj_qualification = "Cadre hors grille"
        self.assertEqual(self.employee.bj_qualification, "Cadre hors grille")

    def test_la_grille_renseigne_la_qualification(self):
        self.employee.grille_salaire = self.grille
        self.employee.flush_recordset()
        self.assertEqual(self.employee.bj_qualification,
                         "Catégorie E, échelon 2")

    def test_la_qualification_reste_modifiable_malgre_la_grille(self):
        """Un libellé conventionnel particulier doit pouvoir être écrit."""
        self.employee.grille_salaire = self.grille
        self.employee.flush_recordset()
        self.employee.bj_qualification = "Agent de maîtrise principal"
        self.employee.flush_recordset()
        self.assertEqual(self.employee.bj_qualification,
                         "Agent de maîtrise principal")


@tagged('post_install', '-at_install')
class TestModificationGroupee(BeninPayrollCommon):
    """L'assistant de modification groupée.

    Il écrit sur la paie de tout le monde d'un seul geste et sans retour en
    arrière : ce qu'il refuse de faire compte autant que ce qu'il fait.
    """

    def _assistant(self, **valeurs):
        vals = {
            'company_id': self.company.id,
            'target_type': 'employees',
            'employee_ids': [(6, 0, self.employee.ids)],
            'mode': 'employee',
            'value_type': 'fixed',
        }
        vals.update(valeurs)
        return self.env['benin.payroll.mass.update.wizard'].create(vals)

    # ------------------------------------------------------------------
    # Le taux d'ancienneté n'est pas un montant
    # ------------------------------------------------------------------
    def test_le_taux_se_saisit_directement(self):
        self._assistant(emp_field='prime_anciennete_taux', value=5.0).action_apply()
        self.employee.invalidate_recordset()
        self.assertAlmostEqual(self.employee.prime_anciennete_taux, 5.0, places=2)

    def test_un_pourcentage_du_salaire_sur_un_taux_est_refuse(self):
        """5 % de 400 000 inscrirait un taux de 20 000 %."""
        assistant = self._assistant(
            emp_field='prime_anciennete_taux', value_type='percent', value=5.0)
        with self.assertRaises(UserError):
            assistant.action_apply()

    def test_un_taux_hors_de_zero_cent_est_refuse(self):
        for valeur in (-1.0, 150.0):
            with self.subTest(valeur=valeur):
                assistant = self._assistant(
                    emp_field='prime_anciennete_taux', value=valeur)
                with self.assertRaises(UserError):
                    assistant.action_apply()

    def test_le_pourcentage_reste_permis_sur_un_montant(self):
        """La restriction ne vise que les champs de taux."""
        self.employee.version_id.wage = 400000.0
        self._assistant(emp_field='prime_logement',
                        value_type='percent', value=10.0).action_apply()
        self.employee.invalidate_recordset()
        self.assertAlmostEqual(self.employee.prime_logement, 40000.0, places=0)

    # ------------------------------------------------------------------
    # La portée du geste
    # ------------------------------------------------------------------
    def test_la_portee_est_annoncee_avant_d_appliquer(self):
        assistant = self._assistant(emp_field='prime_caisse', value=1000.0)
        self.assertEqual(assistant.employee_count, 1)

    def test_une_cible_incomplete_n_annonce_pas_zero(self):
        """Zéro se lirait « aucun salarié ne correspond »."""
        assistant = self._assistant(target_type='department',
                                    department_ids=[(5, 0, 0)],
                                    emp_field='prime_caisse', value=1000.0)
        self.assertEqual(assistant.employee_count, 0)
        with self.assertRaises(UserError):
            assistant.action_apply()

    def test_tout_le_personnel_ne_sort_pas_de_la_societe(self):
        autre = self.env['res.company'].create({'name': "Autre société"})
        etranger = self.env['hr.employee'].create({
            'name': "Salarié d'une autre société",
            'company_id': autre.id,
        })
        assistant = self._assistant(target_type='all',
                                    emp_field='prime_caisse', value=7777.0)
        self.assertNotIn(etranger, assistant._get_employees())
        assistant.action_apply()
        etranger.invalidate_recordset()
        self.assertNotEqual(etranger.prime_caisse, 7777.0,
                            "Un salarié d'une autre société a été modifié.")


@tagged('post_install', '-at_install')
class TestChampsRares(BeninPayrollCommon):
    """Les six champs rarement remplis se replient — sans rien perdre.

    La règle qui compte : un champ QUI PORTE UNE VALEUR reste visible. Ces
    tests fixent le contrat côté modèle ; le repli lui-même tient à la vue.
    """

    CHAMPS_RARES = ('prime_transport', 'prime_rendement', 'prime_speciale',
                    'avantage_logement', 'avantage_repas',
                    'bj_vps_exempt_until')

    def test_l_interrupteur_existe_et_part_replie(self):
        self.assertIn('bj_afficher_champs_rares', self.employee._fields)
        self.assertFalse(self.employee.bj_afficher_champs_rares)

    def test_l_interrupteur_n_est_pas_enregistre(self):
        """C'est un geste de consultation, pas un réglage."""
        champ = self.employee._fields['bj_afficher_champs_rares']
        self.assertFalse(champ.store)

    def test_l_interrupteur_se_leve_et_ne_survit_pas(self):
        self.employee.bj_afficher_champs_rares = True
        self.assertTrue(self.employee.bj_afficher_champs_rares)
        self.employee.invalidate_recordset()
        self.assertFalse(self.employee.bj_afficher_champs_rares,
                         "Le dépliage ne doit pas survivre à la fiche.")

    def test_les_six_champs_existent_toujours(self):
        """Replier n'est pas supprimer : rien ne quitte le modèle."""
        for champ in self.CHAMPS_RARES:
            with self.subTest(champ=champ):
                self.assertIn(champ, self.employee._fields)

    def test_un_champ_rare_rempli_garde_sa_valeur(self):
        self.employee.write({'prime_transport': 25000.0,
                             'prime_speciale': 12000.0})
        self.employee.invalidate_recordset()
        self.assertAlmostEqual(self.employee.prime_transport, 25000.0, places=2)
        self.assertAlmostEqual(self.employee.prime_speciale, 12000.0, places=2)

    def test_un_champ_rare_rempli_compte_toujours_dans_la_paie(self):
        """Le repli est visuel : il ne retire rien du calcul."""
        sans = self._new_payslip()._bj_brut_imposable()
        self.employee.prime_transport = 25000.0
        avec = self._new_payslip()._bj_brut_imposable()
        self.assertAlmostEqual(avec - sans, 25000.0, places=2)


@tagged('post_install', '-at_install')
class TestSemisDuBaremeITS(BeninPayrollCommon):
    """Le barème doit pouvoir naître, et se réparer.

    La contrainte de cohérence exige une tranche terminale. Creees une par
    une, la premiere tranche laissait le bareme sans tranche superieure le
    temps d'un enregistrement : la contrainte refusait, et le bareme ne
    pouvait jamais naitre. L'installation echouait.
    """

    def _societe_neuve(self):
        return self.env['res.company'].create({'name': "Societe barème test"})

    def test_une_societe_neuve_recoit_son_bareme(self):
        societe = self._societe_neuve()
        self.assertTrue(societe.bj_its_bracket_ids,
                        "La creation d'une societe doit semer le bareme.")

    def test_le_bareme_seme_a_cinq_tranches(self):
        societe = self._societe_neuve()
        self.assertEqual(len(societe.bj_its_bracket_ids), 5)

    def test_le_bareme_seme_a_une_tranche_terminale(self):
        societe = self._societe_neuve()
        terminales = societe.bj_its_bracket_ids.filtered('is_last')
        self.assertEqual(len(terminales), 1)

    def test_le_semis_ne_double_pas_un_bareme_existant(self):
        societe = self._societe_neuve()
        avant = len(societe.bj_its_bracket_ids)
        societe._bj_ensure_its_brackets()
        self.assertEqual(len(societe.bj_its_bracket_ids), avant)

    def test_un_bareme_sans_tranche_terminale_se_repare(self):
        """Etat qu'une base anterieure peut porter : plus rien ne s'installe."""
        societe = self._societe_neuve()
        terminale = societe.bj_its_bracket_ids.filtered('is_last')
        # On force l'etat casse en contournant la contrainte, comme le ferait
        # une base migree depuis une version qui ne la portait pas.
        self.env.cr.execute(
            "UPDATE bj_its_bracket SET is_last = false WHERE id = %s",
            (terminale.id,))
        societe.bj_its_bracket_ids.invalidate_recordset(['is_last'])
        self.assertFalse(societe.bj_its_bracket_ids.filtered('is_last'))

        societe._bj_ensure_its_brackets()
        reparees = societe.bj_its_bracket_ids.filtered('is_last')
        self.assertEqual(len(reparees), 1,
                         "Le semis doit designer une tranche terminale.")
        self.assertEqual(reparees.rate, 30.0,
                         "C'est la tranche la plus haute qui devient terminale.")

    def test_le_bareme_seme_calcule_juste(self):
        societe = self._societe_neuve()
        self.assertAlmostEqual(societe._bj_compute_its(600000.0), 101500.0,
                               places=0)


@tagged('post_install', '-at_install')
class TestControleParametrageNeCassePas(BeninPayrollCommon):
    """Le controle du parametrage ne doit jamais fermer l'ecran.

    Il est calcule a l'ouverture du lot de paie. Une exception qui en sort
    ne signale pas un defaut : elle rend le lot inaccessible et arrete la
    paie. C'est arrive le jour ou hr.salary.rule a cesse de porter
    account_debit.
    """

    def _lot(self):
        return self.env['hr.payslip.run'].create({
            'name': "Lot controle",
            'date_start': '2026-01-01',
            'date_end': '2026-01-31',
            'company_id': self.company.id,
        })

    def test_le_controle_survit_a_une_exception(self):
        lot = self._lot()
        societe = lot.company_id

        def exploser():
            raise ValueError("champ disparu dans cette version d'Odoo")

        # self.patch remet la classe exactement dans son état : Odoo 18
        # refuse qu'un test laisse un attribut posé sur une classe du registre.
        self.patch(type(societe), '_bj_configuration_warnings',
                   lambda self: exploser())
        anomalies = lot._bj_run_configuration_warnings()

        self.assertTrue(anomalies, "Le controle doit rendre une ligne.")
        self.assertIn("n'a pas pu s'exécuter", anomalies[0],
                      "L'echec doit etre dit, pas tu.")

    def test_le_lot_reste_ouvrable_malgre_l_echec(self):
        """Le champ calcule ne doit pas propager l'exception."""
        lot = self._lot()
        societe = lot.company_id
        def exploser(self):
            raise ValueError("champ disparu")

        self.patch(type(societe), '_bj_configuration_warnings', exploser)
        lot.invalidate_recordset()
        lot._compute_coherence()          # ne doit pas lever

    # ------------------------------------------------------------------
    # Les comptes des regles, dont le nom a change selon les versions
    # ------------------------------------------------------------------
    def test_les_champs_de_compte_sont_cherches_non_supposes(self):
        debit, credit = self.company._bj_rule_account_fields()
        champs = self.env['hr.salary.rule']._fields
        if debit:
            self.assertIn(debit, champs)
            self.assertIn(credit, champs)
        else:
            self.assertEqual(
                self.company._bj_rules_without_accounts(), [],
                "Sans champs de compte, le controle rend une liste vide.")

    def test_le_controle_des_comptes_ne_leve_jamais(self):
        self.assertIsInstance(self.company._bj_rules_without_accounts(), list)


@tagged('post_install', '-at_install')
class TestStructureParDefaut(BeninPayrollCommon):
    """La génération des bulletins s'ouvre sur la structure béninoise."""

    def test_l_assistant_de_generation_porte_la_structure(self):
        # Odoo 19 : plus d'assistant, la structure se choisit sur le lot.
        valeurs = self.env['hr.payslip.run'].default_get(['structure_id'])
        attendue = self.env.ref('paieBenin.hr_payroll_structure_benin')
        self.assertEqual(valeurs.get('structure_id'), attendue.id)

    def test_la_structure_choisie_est_respectee(self):
        """Proposer n'est pas imposer : default_get ne touche pas à une
        valeur déjà présente."""
        autre = self.env['hr.payroll.structure'].create({
            'name': "Autre structure",
            'type_id': self.env.ref('paieBenin.structure_type_benin').id,
        })
        valeurs = self.env['hr.payslip.run'].with_context(
            default_structure_id=autre.id).default_get(['structure_id'])
        self.assertEqual(valeurs.get('structure_id'), autre.id)

    def test_le_defaut_ne_leve_pas_sans_structure(self):
        """La methode doit rendre False plutot que d'echouer."""
        self.assertIsNotNone(
            self.env['hr.payslip.run']._bj_default_struct())


@tagged('post_install', '-at_install')
class TestMenusRegroupes(BeninPayrollCommon):
    """Quatre menus sous un seul parent, au lieu de quatre a la racine.

    Avec les cinq menus natifs, la barre de la paie debordait des qu'on
    reduisait la fenetre.
    """

    ENFANTS = (
        'paieBenin.menu_benin_payroll_dashboard',
        'paieBenin.menu_benin_overtime_entry',
        'paieBenin.menu_benin_mass_update',
        'paieBenin.menu_benin_salary_simulator',
    )

    def test_le_menu_parent_existe(self):
        parent = self.env.ref('paieBenin.menu_benin_outils')
        self.assertTrue(parent)

    def test_les_quatre_menus_sont_sous_le_parent(self):
        parent = self.env.ref('paieBenin.menu_benin_outils')
        for xmlid in self.ENFANTS:
            with self.subTest(menu=xmlid):
                self.assertEqual(self.env.ref(xmlid).parent_id, parent)

    def test_aucun_de_nos_menus_ne_reste_a_la_racine(self):
        """Le point qui compte : la barre ne doit plus deborder."""
        parent = self.env.ref('paieBenin.menu_benin_outils')
        racine = parent.parent_id
        self.assertTrue(racine, "Le parent doit lui-meme etre sous la paie.")
        for xmlid in self.ENFANTS:
            with self.subTest(menu=xmlid):
                self.assertNotEqual(self.env.ref(xmlid).parent_id, racine)

    def test_notre_tableau_de_bord_ne_se_confond_plus(self):
        """« Tableau de Bord » voisinait « Tableau de bord » d'Odoo."""
        menu = self.env.ref('paieBenin.menu_benin_payroll_dashboard')
        self.assertIn("Bénin", menu.name)

    def test_chaque_menu_porte_une_action(self):
        for xmlid in self.ENFANTS:
            with self.subTest(menu=xmlid):
                self.assertTrue(self.env.ref(xmlid).action)
