# -*- coding: utf-8 -*-
"""Treizième mois : prorata sur les mois de présence, assiette, impôt.

Trois pièges que ces tests verrouillent.

Le premier : une gratification annuelle proratisée comme un salaire mensuel.
Le 13ème mois ne se compte pas en jours du mois mais en mois de présence sur
l'année civile — et le mois incomplet suit la convention de prorata de la
société, pas une seconde convention écrite ici. C'est à cette condition que
la gratification vaut exactement un douzième de la rémunération de l'année.

Le deuxième : deux prorata sur le même bulletin, qui ne doivent pas se
mêler. Le bulletin de décembre porte la paie du mois ET la gratification ;
le salaire s'y proratise sur les JOURS du mois, la gratification sur les
MOIS de l'année. Une embauche en cours de décembre réduit donc les deux,
mais pas dans le même rapport.

Le troisième : l'impôt de l'article 126 annulé par des doublons. Le bulletin
ordinaire du mois servait à la fois à constituer le total des rémunérations
du mois et à retrancher l'impôt déjà retenu. Pris au pluriel — brouillons
d'essai, recalculs abandonnés — il retranchait plusieurs fois cet impôt,
jusqu'à ramener la retenue à zéro sans que rien ne le signale.
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestTreiziemeMois(BeninPayrollCommon):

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

    def _lot_13m(self, date_start='2026-12-01', date_end='2026-12-31'):
        return self.env['hr.payslip.run'].create({
            'name': "13ème mois 2026",
            'date_start': date_start,
            'date_end': date_end,
            'is_13th_month': True,
        })

    def _bulletin_13m(self, **values):
        slip = self._new_payslip(date_from='2026-12-01', date_to='2026-12-31',
                                 **values)
        slip.payslip_run_id = self._lot_13m()
        return slip

    # -- Année complète -------------------------------------------------
    def test_a_full_year_gives_a_whole_month(self):
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        slip.compute_sheet()
        self.assertEqual(slip._bj_13m_months_presence(), 12.0)
        self.assertAlmostEqual(slip._bj_13m_value(), 200000.0, places=2)
        # Le salaire du mois reste dû : le bulletin porte les deux.
        self.assertAlmostEqual(slip._bj_base_salary_paye(), 200000.0, places=2)
        self.assertAlmostEqual(slip._bj_brut_imposable(), 400000.0, places=2)

    # -- Prorata sur les mois de présence --------------------------------
    def test_the_gratification_follows_the_months_of_presence(self):
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        slip.bj_13m_months = 6.0
        slip.compute_sheet()
        self.assertAlmostEqual(slip._bj_13m_value(), 100000.0, places=2)
        # Le prorata des MOIS ne touche pas le salaire du mois.
        self.assertAlmostEqual(slip._bj_base_salary_paye(), 200000.0, places=2)
        self.assertIn("6 mois sur 12", slip._bj_13m_label())

    def test_an_incomplete_month_follows_the_company_convention(self):
        """Embauche le 15/03 : mars vaut la fraction retenue par la société.

        Deux conventions existent dans le module et une seule doit servir.
        En jours calendaires, mars vaut 17/31 ; en trentièmes, 17/30. Le
        13ème mois doit suivre celle du bulletin de mars, sinon la même
        entrée en cours de mois se compte de deux façons dans le même
        dossier de paie.
        """
        self._fixer_embauche('2026-03-15')
        slip = self._bulletin_13m()

        self.company.bj_prorata_basis = 'calendar'
        attendu = round(17.0 / 31.0 + 9.0, 4)
        self.assertAlmostEqual(slip._bj_13m_months_presence(), attendu,
                               places=3)
        slip.compute_sheet()
        self.assertAlmostEqual(slip._bj_13m_value(),
                               round(200000.0 * attendu / 12.0), places=0)

        self.company.bj_prorata_basis = 'thirty'
        attendu = round(17.0 / 30.0 + 9.0, 4)
        self.assertAlmostEqual(slip._bj_13m_months_presence(), attendu,
                               places=3)

    def test_the_gratification_is_one_twelfth_of_the_year(self):
        """Propriété qui résume la règle, et la seule qui se vérifie à la main.

        Salariée embauchée le 15/03 à 200 000 F : elle a perçu mars au
        prorata puis neuf mois pleins. Sa gratification doit être le douzième
        de ce total — c'est ainsi que le comptable la contrôlera.
        """
        self.company.bj_prorata_basis = 'calendar'
        self._fixer_embauche('2026-03-15')
        slip = self._bulletin_13m()
        slip.compute_sheet()
        brut_mars = 200000.0 * 17.0 / 31.0
        annee = brut_mars + 9.0 * 200000.0
        self.assertAlmostEqual(slip._bj_13m_value(), round(annee / 12.0),
                               delta=1.0)

    # -- Montant imposé ---------------------------------------------------
    def test_a_manual_amount_wins_over_the_computation(self):
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        slip.bj_13m_months = 6.0
        slip.bj_13m_amount = 75000.0
        slip.compute_sheet()
        self.assertAlmostEqual(slip._bj_13m_value(), 75000.0, places=2)
        self.assertAlmostEqual(slip._bj_base_salary_paye(), 200000.0, places=2)
        # Le libellé ne doit plus annoncer un prorata que le montant contredit.
        self.assertEqual(slip._bj_13m_label(), "Treizième mois")

    # -- La gratification est une rémunération ----------------------------
    def test_the_gratification_feeds_the_contribution_bases(self):
        """Elle entre dans le brut, donc dans la CNSS et dans l'ITS."""
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        slip.bj_13m_months = 6.0
        slip.compute_sheet()
        # Salaire du mois 200 000 + gratification de six mois 100 000.
        self.assertAlmostEqual(slip._bj_brut_imposable(), 300000.0, places=2)
        self.assertAlmostEqual(slip._bj_base_cotisable(), 300000.0, places=2)
        self.assertGreater(slip.its_tax_amount, 0.0)

    # -- Assiette ---------------------------------------------------------
    def test_each_permanent_prime_is_decided_on_its_own(self):
        """Chaque prime entre dans l'assiette selon son propre réglage."""
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        slip.write({'prime_transport': 20000.0, 'prime_anciennete': 30000.0})

        self.company.write({'bj_13m_prime_transport': False,
                            'bj_13m_prime_anciennete': True})
        self.assertAlmostEqual(slip._bj_13m_assiette(), 230000.0, places=2)
        self.assertAlmostEqual(slip._bj_13m_value(), 230000.0, places=2)

        self.company.write({'bj_13m_prime_transport': True,
                            'bj_13m_prime_anciennete': False})
        self.assertAlmostEqual(slip._bj_13m_assiette(), 220000.0, places=2)

        self.company.write({'bj_13m_prime_transport': False,
                            'bj_13m_prime_anciennete': False})
        self.assertAlmostEqual(slip._bj_13m_assiette(), 200000.0, places=2)

    def test_the_delivered_assiette_follows_the_arbitration(self):
        """Réglages livrés : les éléments fixes du poste, et eux seuls.

        Transport et rendement sortent — l'un rembourse un frais, l'autre est
        variable par nature. Le logement sort par défaut, à trancher sur les
        contrats.
        """
        self.assertTrue(self.company.bj_13m_prime_anciennete)
        self.assertTrue(self.company.bj_13m_prime_responsabilite)
        self.assertTrue(self.company.bj_13m_prime_caisse)
        self.assertFalse(self.company.bj_13m_prime_transport)
        self.assertFalse(self.company.bj_13m_prime_rendement)
        self.assertFalse(self.company.bj_13m_prime_logement)

    def test_the_gratification_is_never_computed_on_itself(self):
        """Ni les primes variables ni les avantages n'entrent dans l'assiette.

        Les y faire entrer rendrait le calcul circulaire : la gratification
        se nourrirait de l'indemnité de congés et d'elle-même.
        """
        self._fixer_embauche('2025-01-01')
        self.company.bj_13m_prime_anciennete = True
        slip = self._bulletin_13m()
        slip.write({
            'primes_diverses': 30000.0,
            'prime_speciale': 40000.0,
            'avantage_logement': 50000.0,
            'bj_indemnite_conges_rupture': 60000.0,
        })
        self.assertAlmostEqual(slip._bj_13m_assiette(), 200000.0, places=2)

    # -- Le bulletin porte les deux ---------------------------------------
    def test_the_payslip_carries_the_salary_and_the_gratification(self):
        """Un seul document en décembre : la paie du mois ET la gratification.

        C'est la règle posée par le cabinet. La conception précédente fermait
        le bulletin sur la seule gratification et neutralisait tout le reste ;
        le salarié recevait deux documents pour le même mois.
        """
        self._fixer_embauche('2025-01-01')
        self.company.bj_13m_prime_transport = False
        slip = self._bulletin_13m()
        slip.write({
            'prime_transport': 20000.0,
            'primes_diverses': 30000.0,
            'montant_heures_sup': 10000.0,
        })
        slip.compute_sheet()

        self.assertAlmostEqual(slip._bj_13m_value(), 200000.0, places=2)
        # Tout ce que la conception précédente neutralisait est de nouveau dû.
        self.assertAlmostEqual(slip._bj_prime_payee('prime_transport'),
                               20000.0, places=2)
        self.assertAlmostEqual(slip._bj_primes_diverses(), 30000.0, places=2)
        self.assertAlmostEqual(slip._bj_montant_heures_sup(), 10000.0,
                               places=2)
        # Salaire 200 000 + transport 20 000 + diverses 30 000
        # + gratification 200 000, puis les heures supplémentaires.
        self.assertAlmostEqual(slip._bj_brut_hors_heures_sup(), 450000.0,
                               places=2)
        self.assertAlmostEqual(slip._bj_brut_imposable(), 460000.0, places=2)

        # La gratification porte sa propre ligne, et une seule.
        ligne = slip.line_ids.filtered(lambda l: l.code == 'PRIME_13M')
        self.assertEqual(len(ligne), 1,
                         "La gratification doit porter une ligne dédiée.")
        self.assertAlmostEqual(ligne.total, 200000.0, places=2)

    # -- L'article 126 laisse sa décomposition -----------------------------
    def test_the_exceptional_tax_records_how_it_was_computed(self):
        """Le bulletin doit garder la trace du calcul, pas seulement son
        résultat.

        La ligne « ITS » dit un montant. Ni le salaire moyen qui l'a
        produit, ni le réglage appliqué. La lecture du « salaire moyen des
        douze derniers mois » faisant l'objet d'un rescrit, il faut pouvoir
        refaire le calcul bulletin par bulletin et chiffrer l'écart avec
        l'autre lecture.
        """
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        slip.compute_sheet()
        self.assertTrue(slip._bj_is_exceptional())

        self.assertGreater(slip.bj_its_126_moyen, 0.0)
        self.assertGreater(slip.bj_its_126_total, 0.0)
        self.assertTrue(slip.bj_its_126_detail)
        self.assertIn("126", slip.bj_its_126_detail)
        # La decomposition doit redonner l'impot affiche.
        self.assertAlmostEqual(
            slip.bj_its_126_impot, slip._bj_its_article_126() or 0.0,
            places=2)
        # Et le total doit etre celui qui a servi : le reconstituer a la
        # main sur la decomposition doit retomber dessus.
        impot_moyen = self.company._bj_compute_its(slip.bj_its_126_moyen)
        self.assertAlmostEqual(
            impot_moyen * slip.bj_its_126_total / slip.bj_its_126_moyen,
            slip.bj_its_126_impot, delta=1.0)

    def test_an_ordinary_payslip_records_no_decomposition(self):
        """Pas d'exceptionnel, pas de trace à conserver."""
        self._fixer_embauche('2025-01-01')
        slip = self._new_payslip(date_from='2026-05-01', date_to='2026-05-31')
        slip.compute_sheet()
        if slip._bj_is_exceptional():
            self.skipTest("Ce bulletin porte un élément exceptionnel.")
        self.assertFalse(slip.bj_its_126_detail)
        self.assertEqual(slip.bj_its_126_impot, 0.0)

    # -- La gratification est figée sur le bulletin ------------------------
    def test_the_gratification_is_frozen_on_the_payslip(self):
        """L'annexe et le reçu lisent des champs, pas des lignes.

        « Treizième mois (montant forcé) » est un champ de SAISIE : il reste
        à zéro tant que personne ne force rien. La gratification n'existait
        donc que sous forme de ligne, et n'atteignait ni l'annexe DGI-CNSS
        ni le reçu pour solde de tout compte.
        """
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        slip.compute_sheet()

        ligne = slip.line_ids.filtered(lambda l: l.code == 'PRIME_13M')
        self.assertEqual(len(ligne), 1)
        self.assertGreater(slip.bj_13m_montant, 0.0,
                           "Le montant retenu doit être inscrit au bulletin.")
        self.assertAlmostEqual(slip.bj_13m_montant, ligne.total, places=2,
                               msg="Le champ et la ligne doivent dire le "
                                   "même montant.")
        self.assertGreater(slip.bj_13m_mois_retenus, 0.0)
        self.assertEqual(slip.bj_13m_amount, 0.0,
                         "Le champ de saisie reste vide : rien n'est forcé.")

    def test_the_frozen_gratification_never_outlives_its_line(self):
        """Ce que le calcul pose, le calcul le retire."""
        if 'bj_13m_eligible' not in self.employee._fields:
            self.skipTest("Champ de droit absent sur cette base.")
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        slip.compute_sheet()
        self.assertGreater(slip.bj_13m_montant, 0.0)

        self.employee.bj_13m_eligible = False
        slip.compute_sheet()

        self.assertFalse(slip.line_ids.filtered(lambda l: l.code == 'PRIME_13M'))
        self.assertEqual(slip.bj_13m_montant, 0.0,
                         "Un champ figé qui survit à sa ligne déclarerait "
                         "une gratification qui n'a pas été versée.")
        self.assertEqual(slip.bj_13m_mois_retenus, 0.0)

    # -- Le taux de l'article 126 ne dépend plus du passé ------------------
    def test_the_average_salary_does_not_inherit_the_history(self):
        """Le salaire moyen se lit sur le bulletin, pas sur l'historique.

        La moyenne des douze bulletins précédents hérite de tout ce que
        l'historique porte de travers : un mois d'embauche partiel, un
        bulletin absent, un bulletin calculé par une version fautive. Pour
        une salariée entrée le 15 mars avec deux bulletins manquants, elle
        tombait à 318 387 F et l'impôt à 83 805 F au lieu de 88 613 F —
        4 808 F non retenus, dont la société répond devant la DGI.
        """
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        slip.compute_sheet()
        self.assertGreater(slip._bj_13m_value(), 0.0,
                           "Le bulletin doit porter une gratification.")

        self.company.bj_its_126_assiette = 'mois'
        moyen = slip._bj_salaire_moyen()
        self.assertAlmostEqual(moyen, slip._bj_remuneration_ordinaire(),
                               places=2)
        self.assertLess(
            moyen, slip._bj_its_base() - 1.0,
            "Le salaire moyen doit être net de l'exceptionnel : l'y laisser "
            "ferait servir la gratification de base à son propre impôt.")

    def test_a_further_past_payslip_does_not_move_this_month_tax(self):
        """Un bulletin antérieur de plus ne doit pas déplacer l'impôt."""
        self._fixer_embauche('2025-01-01')
        self.company.bj_its_126_assiette = 'mois'
        slip = self._bulletin_13m()
        slip.compute_sheet()
        avant = slip._bj_its_article_126()
        if avant is None:
            self.skipTest("L'atténuation ne s'applique pas ici.")

        passe = self._new_payslip(date_from='2025-11-01', date_to='2025-11-30')
        passe.compute_sheet()
        passe.state = 'done'
        slip.invalidate_recordset()

        self.assertAlmostEqual(
            slip._bj_its_article_126(), avant, delta=1.0,
            msg="Le salaire moyen se lit sur le bulletin : l'historique ne "
                "doit plus en déplacer le taux.")

    # -- L'impôt d'un collègue ne bouge pas --------------------------------
    def test_a_payslip_without_a_gratification_is_not_exceptional(self):
        """Le caractère exceptionnel se lit sur le bulletin, pas sur le lot.

        Il se lisait sur le LOT : tout bulletin d'un lot coché relevait de
        l'article 126, gratification ou non. Une salariée sans gratification
        a ainsi vu son ITS passer de 43 000 à 40 667 F parce qu'un collègue
        partait, à données de paie identiques. Le traitement d'un salarié ne
        doit pas déplacer l'impôt d'un autre.
        """
        if 'bj_13m_eligible' not in self.employee._fields:
            self.skipTest("Champ de droit absent sur cette base.")
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        self.employee.bj_13m_eligible = False
        slip.compute_sheet()

        self.assertEqual(slip._bj_13m_value(), 0.0)
        self.assertFalse(
            slip._bj_is_exceptional(),
            "Sans gratification ni indemnité de rupture, le bulletin ne "
            "relève pas de l'article 126, quel que soit le réglage du lot.")

    # -- Le droit décide de la ligne, pas du bulletin ---------------------
    def test_an_employee_without_the_right_still_gets_paid(self):
        """Décocher le droit retire la gratification, pas la paie du mois.

        Le filtre se tenait sur la SÉLECTION des salariés, du temps où la
        gratification faisait bulletin à part. L'y laisser aurait privé les
        non-ayants droit de leur paie de décembre.
        """
        self._fixer_embauche('2025-01-01')
        if 'bj_13m_eligible' not in self.employee._fields:
            self.skipTest("Champ de droit absent sur cette base.")
        slip = self._bulletin_13m()
        self.employee.bj_13m_eligible = False
        slip.compute_sheet()
        self.assertEqual(slip._bj_13m_value(), 0.0)
        self.assertAlmostEqual(slip._bj_brut_imposable(), 200000.0, places=2,
                               msg="Le salarié sans droit au 13ème mois doit "
                                   "garder sa paie du mois.")

    # -- Le libellé ne ment pas -------------------------------------------
    def test_the_gratification_line_names_itself(self):
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        slip.compute_sheet()
        self.assertIn("Treizième mois", slip._bj_13m_label())
        # Et la ligne de salaire garde son nom : le bulletin porte les deux,
        # chacune sous son libellé.
        self.assertNotIn(
            "Treizième",
            slip._bj_prorata_rule_label("Salaire de Base") or "")

    # -- Pas de prorata de jours ------------------------------------------
    def test_days_of_the_month_do_not_prorate_the_gratification(self):
        """Deux prorata sur le même bulletin, et ils ne se mêlent pas.

        Le salaire de décembre se proratise sur les JOURS du mois ; la
        gratification sur les MOIS de l'année civile. Une embauche le 15/12
        réduit donc le salaire à 17/31, et la gratification à 17/31 de
        douzième — deux rapports différents que rien ne doit confondre.
        """
        self.company.bj_prorata_basis = 'calendar'
        self._fixer_embauche('2026-12-15')
        slip = self._bulletin_13m()
        slip.compute_sheet()
        # 17 jours de décembre sur 31 = 0,5484 mois sur 12.
        mois = round(17.0 / 31.0, 4)
        self.assertAlmostEqual(slip._bj_13m_months_presence(), mois, places=3)
        # Le salaire suit les jours du mois.
        self.assertAlmostEqual(slip.bj_prorata_ratio, 17.0 / 31.0, places=3)
        # La gratification suit les mois de l'année.
        self.assertAlmostEqual(slip._bj_13m_value(),
                               round(200000.0 * mois / 12.0), delta=1.0)

    # -- Article 126 : un seul bulletin ordinaire par mois ----------------
    def _bulletin_ordinaire(self, **values):
        return self._new_payslip(date_from='2026-12-01', date_to='2026-12-31',
                                 **values)

    def test_duplicate_payslips_do_not_wipe_the_tax(self):
        """Des doublons du mois ne doivent pas annuler la retenue.

        Le calcul de l'article 126 retranche l'impôt déjà porté par le
        bulletin ordinaire du mois. Comptés en plusieurs exemplaires, ces
        impôts se cumulaient et dépassaient l'impôt dû : six bulletins
        d'essai sur octobre ont ramené un ITS à zéro.
        """
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        for _i in range(3):
            self._bulletin_ordinaire().compute_sheet()

        ordinaires = slip._bj_bulletin_ordinaire_du_mois()
        self.assertEqual(len(ordinaires), 1,
                         "L'article 126 ne doit retenir qu'un seul bulletin "
                         "ordinaire par mois.")

    def test_a_validated_payslip_wins_over_a_draft_duplicate(self):
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        brouillon = self._bulletin_ordinaire()
        brouillon.compute_sheet()
        valide = self._bulletin_ordinaire()
        valide.compute_sheet()
        valide.state = 'done'

        retenu = slip._bj_bulletin_ordinaire_du_mois()
        self.assertEqual(retenu, valide,
                         "Le bulletin validé doit primer sur le brouillon.")

    def test_a_cancelled_payslip_is_not_the_payslip_of_the_month(self):
        etats = [valeur for valeur, _libelle in self.env['hr.payslip']
                 .fields_get(['state'])['state']['selection']]
        if 'cancel' not in etats:
            self.skipTest("Pas d'état « annulé » sur cette version d'Odoo.")
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        annule = self._bulletin_ordinaire()
        annule.compute_sheet()
        annule.state = 'cancel'

        self.assertFalse(slip._bj_bulletin_ordinaire_du_mois(),
                         "Un bulletin annulé n'est pas une rémunération du "
                         "mois.")

    # -- Article 126 : le diviseur est un réglage --------------------------
    def test_the_average_divisor_is_a_setting(self):
        """Douze mois : période de référence, ou diviseur fixe.

        L'écart n'est pas théorique. Pour un salarié de deux mois
        d'ancienneté, diviser par douze divise la moyenne par six, la fait
        tomber sous le seuil imposable et exonère la gratification.
        """
        self._fixer_embauche('2026-01-01')
        for debut, fin in (('2026-10-01', '2026-10-31'),
                           ('2026-11-01', '2026-11-30')):
            precedent = self._new_payslip(date_from=debut, date_to=fin)
            precedent.compute_sheet()
            precedent.state = 'done'

        slip = self._bulletin_13m()

        self.company.bj_its_126_divisor = 'history'
        sur_les_mois = slip._bj_salaire_moyen()
        self.company.bj_its_126_divisor = 'twelve'
        sur_douze = slip._bj_salaire_moyen()

        self.assertGreater(sur_les_mois, 0.0)
        self.assertAlmostEqual(sur_les_mois / sur_douze, 6.0, places=3,
                               msg="Deux bulletins : le diviseur doit passer "
                                   "de 2 à 12.")

    # -- Article 126 : l'impôt ne reste pas périmé -------------------------
    def test_the_exceptional_tax_follows_the_other_payslips(self):
        """L'impôt du 13ème mois suit l'apparition de la paie du mois.

        Le piege : `its_tax_amount` est un champ stocké, et l'article 126 le
        fait dépendre d'AUTRES bulletins, qui ne peuvent pas être déclarés
        comme dépendances. Sans invalidation explicite, generer la paie
        ordinaire de décembre APRÈS le bulletin de gratification laisse
        celui-ci porter un impôt calculé sans elle — et un recalcul le
        reproduit à l'identique.
        """
        self._fixer_embauche('2026-01-01')
        for debut, fin in (('2026-10-01', '2026-10-31'),
                           ('2026-11-01', '2026-11-30')):
            precedent = self._new_payslip(date_from=debut, date_to=fin)
            precedent.compute_sheet()
            precedent.state = 'done'

        slip = self._bulletin_13m()
        slip.compute_sheet()
        seul = slip.its_tax_amount
        self.assertGreater(seul, 0.0,
                           "La gratification d'un salaire de 200 000 F est "
                           "imposable.")

        # La paie ordinaire de décembre arrive ensuite : le total du mois
        # change, et l'impôt déjà retenu par elle vient en déduction.
        #
        # Elle porte des primes, et ce n'est pas un détail : la formule de
        # l'article 126 est linéaire — ITS(moyenne) × (gratification +
        # ordinaire) ÷ moyenne − ITS(ordinaire). Un bulletin ordinaire du
        # même montant que la moyenne a le même taux effectif, et le terme
        # ajouté annule exactement la déduction : l'impôt ne bougerait pas
        # d'un franc, et le test ne mesurerait rien.
        ordinaire = self._bulletin_ordinaire()
        ordinaire.primes_diverses = 150000.0
        ordinaire.compute_sheet()

        slip.compute_sheet()
        self.assertNotAlmostEqual(
            slip.its_tax_amount, seul, places=0,
            msg="L'impôt du 13ème mois ignore la paie ordinaire du mois "
                "apparue depuis : le calcul est resté périmé.")

    def test_a_departure_in_december_carries_everything(self):
        """Gratification et indemnité de rupture cohabitent désormais.

        La conception précédente les refusait ensemble, et pour une bonne
        raison : la gratification étant le bulletin tout entier, l'indemnité
        s'y serait imprimée sans entrer dans le brut. Plus rien n'étant
        neutralisé, les deux tiennent sur le même bulletin et l'article 126
        les impose sur le total du mois.
        """
        self._fixer_embauche('2025-01-01')
        slip = self._bulletin_13m()
        slip.bj_indemnite_conges_rupture = 30000.0
        slip.compute_sheet()
        self.assertAlmostEqual(slip._bj_indemnites_rupture(), 30000.0,
                               places=2)
        # Salaire 200 000 + gratification 200 000 + indemnité 30 000.
        self.assertAlmostEqual(slip._bj_brut_imposable(), 430000.0, places=2)


@tagged('post_install', '-at_install')
class TestSelectionDesSalaries(BeninPayrollCommon):
    """Le domaine d'Odoo n'est retouche que s'il a la forme attendue.

    Les deux levees de selection ont disparu avec le bulletin distinct : la
    gratification etant une ligne du bulletin du mois, il n'y a plus qu'un
    bulletin par periode, et re-proposer un salarie deja paye ne produirait
    qu'un doublon. Le lecteur de domaine reste : il sert a ne rien reecrire
    qu'on n'ait su lire.
    """

    def _lire(self, domaine):
        return self.env['hr.payslip.run']._bj_domain_version_ids(domaine)

    def test_a_plain_id_domain_is_read(self):
        self.assertEqual(self._lire([('id', 'in', [4, 7])]), [4, 7])
        self.assertEqual(self._lire([['id', 'in', []]]), [])

    def test_anything_else_is_left_alone(self):
        """Forme inattendue : on ne touche pas, plutot que de mal reecrire."""
        for domaine in (
            None,
            [],
            [('employee_id', 'in', [1])],
            [('id', '=', 4)],
            [('id', 'in', [1]), ('company_id', '=', 2)],
            ['&', ('id', 'in', [1]), ('company_id', '=', 2)],
            [('id', 'in', 5)],
            "[('id', 'in', [1])]",
        ):
            self.assertIsNone(self._lire(domaine),
                              "Domaine mal lu : %s" % (domaine,))
