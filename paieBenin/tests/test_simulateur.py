# -*- coding: utf-8 -*-
"""Simulateur de salaire.

Le seul test qui compte vraiment est le premier : le simulateur doit rendre
le chiffre du bulletin. S'il s'en écarte d'un franc, la RH aura deux vérités
et cessera de croire les deux.
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestSimulateurSalaire(BeninPayrollCommon):

    def _simulateur(self, **valeurs):
        vals = {
            'company_id': self.company.id,
            'sens': 'brut_net',
            'date_reference': '2026-01-31',
            'montant': 200000.0,
        }
        vals.update(valeurs)
        return self.env['benin.salary.simulator'].create(vals)

    # ------------------------------------------------------------------
    # Le simulateur et le bulletin disent la même chose
    # ------------------------------------------------------------------
    def test_le_simulateur_rend_le_chiffre_du_bulletin(self):
        slip = self._new_payslip()
        simu = self._simulateur(montant=self.employee.version_id.wage)

        self.assertAlmostEqual(
            simu.res_base_cotisable, slip._bj_base_cotisable(), places=2,
            msg="La base cotisable du simulateur doit être celle du bulletin.")
        self.assertAlmostEqual(
            simu.res_cnss_sal, slip._bj_cnss_employee_amount(), places=2)
        self.assertAlmostEqual(
            simu.res_its_base, slip._bj_its_base(), places=2)
        self.assertAlmostEqual(
            simu.res_its, slip.its_tax_amount, places=0,
            msg="L'impôt simulé doit être celui que le bulletin retiendra.")

    def test_les_primes_entrent_dans_l_assiette(self):
        simu = self._simulateur(montant=200000.0, autres_primes=50000.0)
        self.assertAlmostEqual(simu.res_brut, 250000.0, places=2)
        sans = self._simulateur(montant=200000.0)
        self.assertGreater(simu.res_its, sans.res_its,
                           "Une prime imposable doit augmenter l'impôt.")

    def test_les_avantages_gonflent_le_brut_puis_sortent_du_net(self):
        """Le salarié en jouit, il ne les touche pas en argent."""
        simu = self._simulateur(montant=200000.0, avantages_nature=15000.0)
        sans = self._simulateur(montant=200000.0)
        self.assertAlmostEqual(simu.res_brut - sans.res_brut, 15000.0, places=2)
        self.assertLess(simu.res_net, sans.res_net,
                        "L'avantage est imposé mais n'est pas versé : le net baisse.")

    def test_cas_de_reference_234_000(self):
        """Cas de contrôle externe, brut 234 000 F.

        Repère fourni par la RH et vérifié contre un calculateur indépendant.
        Le barème porte sur le brut ENTIER : les trois tranches imposables
        somment à 234 000, pas à 234 000 moins la CNSS.

            cotisation sociale   3,6 % de 234 000  =   8 424
            tranche ≤ 60 000        0 % de  60 000  =       0
            tranche 60–150 000     10 % de  90 000  =   9 000
            tranche 150–250 000    15 % de  84 000  =  12 600
            impôt                                    =  21 600
            net                                      = 203 976

        Ce test fige le chiffre : c'est lui qui dira si un réglage repasse
        un jour la déduction de la CNSS ou un abattement.
        """
        self.company.write({
            'bj_its_deduct_cnss': False,
            'bj_its_allowance_rate': 0.0,
            'bj_cnss_employee_rate': 3.6,
        })
        simu = self._simulateur(montant=234000.0)
        self.assertAlmostEqual(simu.res_brut, 234000.0, places=2)
        self.assertAlmostEqual(simu.res_cnss_sal, 8424.0, places=0)
        self.assertAlmostEqual(simu.res_its_base, 234000.0, places=0,
                               msg="Le barème porte sur le brut entier.")
        self.assertAlmostEqual(simu.res_its, 21600.0, places=0)
        self.assertAlmostEqual(simu.res_net, 203976.0, places=0)

    def test_le_bulletin_donne_aussi_le_cas_de_reference(self):
        """Le même contrôle, mais sur un vrai bulletin.

        Le simulateur passe par le moteur de paie ; ce test vérifie que le
        moteur lui-même tombe juste, sans l'intermédiaire.
        """
        self.company.write({
            'bj_its_deduct_cnss': False,
            'bj_its_allowance_rate': 0.0,
            'bj_cnss_employee_rate': 3.6,
        })
        self.employee.version_id.wage = 234000.0
        slip = self._new_payslip()
        self.assertAlmostEqual(slip._bj_base_cotisable(), 234000.0, places=0)
        self.assertAlmostEqual(slip._bj_its_base(), 234000.0, places=0)
        self.assertAlmostEqual(slip.its_tax_amount, 21600.0, places=0)
        self.assertAlmostEqual(slip._bj_cnss_employee_amount(), 8424.0, places=0)

    # ------------------------------------------------------------------
    # Le sens inverse
    # ------------------------------------------------------------------
    def test_du_net_vers_le_brut_puis_retour(self):
        """La boucle doit se refermer au franc près."""
        for cible in (100000.0, 250000.0, 500000.0):
            with self.subTest(net=cible):
                inverse = self._simulateur(sens='net_brut', montant=cible)
                base = inverse.res_base
                self.assertGreater(base, cible,
                                   "Le brut est toujours au-dessus du net.")
                retour = self._simulateur(sens='brut_net', montant=base)
                self.assertAlmostEqual(
                    retour.res_net, cible, delta=1.0,
                    msg="Repartir du brut trouvé doit redonner le net visé.")

    def test_le_net_vise_est_atteint_avec_primes(self):
        inverse = self._simulateur(
            sens='net_brut', montant=300000.0,
            prime_transport=25000.0, autres_primes=40000.0,
            avantages_nature=15000.0)
        self.assertAlmostEqual(inverse.res_net, 300000.0, delta=1.0)

    def test_un_net_nul_ne_boucle_pas(self):
        simu = self._simulateur(sens='net_brut', montant=0.0)
        self.assertEqual(simu.res_base, 0.0)
        self.assertEqual(simu.res_net, 0.0)

    # ------------------------------------------------------------------
    # Ce que le simulateur ne doit surtout pas faire
    # ------------------------------------------------------------------
    def test_rien_n_est_ecrit_sur_le_salarie(self):
        avant = {
            'salaire_base_categoriel': self.employee.salaire_base_categoriel,
            'prime_transport': self.employee.prime_transport,
            'avantage_logement': self.employee.avantage_logement,
        }
        simu = self._simulateur(employee_id=self.employee.id, montant=500000.0,
                                prime_transport=99000.0, avantages_nature=88000.0)
        self.assertTrue(simu.res_net)
        self.employee.invalidate_recordset()
        for champ, valeur in avant.items():
            self.assertEqual(
                self.employee[champ], valeur,
                "Le simulateur a modifié « %s » sur la fiche employé." % champ)

    def test_aucun_bulletin_n_est_cree(self):
        Payslip = self.env['hr.payslip']
        avant = Payslip.search_count([])
        self._simulateur(montant=450000.0).res_net
        self.assertEqual(Payslip.search_count([]), avant,
                         "Le simulateur ne doit créer aucun bulletin.")

    # ------------------------------------------------------------------
    # Cohérence du décompte
    # ------------------------------------------------------------------
    def test_le_detail_s_additionne(self):
        """Les lignes affichées doivent redonner le net affiché."""
        simu = self._simulateur(montant=400000.0, prime_transport=20000.0,
                                autres_primes=30000.0, avantages_nature=10000.0)
        attendu = (simu.res_brut - simu.res_avantages_deduits
                   - simu.res_cnss_sal - simu.res_its - simu.res_srtb)
        self.assertAlmostEqual(simu.res_net, attendu, places=2)

    def test_le_cout_employeur_couvre_les_trois_branches(self):
        simu = self._simulateur(montant=400000.0)
        self.assertAlmostEqual(
            simu.res_charges_pat,
            simu.res_cnss_pension + simu.res_cnss_pf
            + simu.res_cnss_atmp + simu.res_vps, places=2)
        self.assertAlmostEqual(
            simu.res_cout_employeur, simu.res_brut + simu.res_charges_pat,
            places=2)


@tagged('post_install', '-at_install')
class TestBaremeDeReference(BeninPayrollCommon):
    """Le barème, ancré sur des valeurs calculées à la main.

    Ces montants ne sont pas repris du code : ils viennent du barème de
    l'article 149 appliqué tranche par tranche. Un changement de taux ou de
    seuil les fera tomber, ce qui est exactement le but — le barème ne doit
    pas bouger sans qu'on le décide.
    """

    def _simulateur(self, montant, **valeurs):
        vals = {
            'company_id': self.company.id,
            'sens': 'brut_net',
            'date_reference': '2026-01-31',
            'montant': montant,
        }
        vals.update(valeurs)
        return self.env['benin.salary.simulator'].create(vals)

    def test_le_cas_600_000(self):
        """Le cas qui a servi de contrôle : 600 000 de brut."""
        simu = self._simulateur(600000.0)
        self.assertAlmostEqual(simu.res_cnss_sal, 21600.0, places=0)
        self.assertAlmostEqual(simu.res_its, 101500.0, places=0)
        self.assertAlmostEqual(simu.res_net, 476900.0, places=0)

    def test_chaque_borne_de_tranche(self):
        """L'impôt cumulé à chaque seuil du barème."""
        attendus = [
            (60000.0, 0.0),        # première tranche, exonérée
            (150000.0, 9000.0),    # + 90 000 à 10 %
            (250000.0, 24000.0),   # + 100 000 à 15 %
            (500000.0, 71500.0),   # + 250 000 à 19 %
            (600000.0, 101500.0),  # + 100 000 à 30 %
        ]
        for brut, impot in attendus:
            with self.subTest(brut=brut):
                self.assertAlmostEqual(
                    self._simulateur(brut).res_its, impot, places=0)

    def test_la_premiere_tranche_ne_paie_rien(self):
        for brut in (1.0, 30000.0, 59999.0, 60000.0):
            with self.subTest(brut=brut):
                self.assertAlmostEqual(
                    self._simulateur(brut).res_its, 0.0, places=2)

    def test_le_bareme_ne_saute_pas_a_la_borne(self):
        """Un franc de plus ne doit pas coûter des milliers d'impôt.

        Un barème progressif est continu : c'est la marge qui change de taux,
        pas le tout. Une erreur d'implémentation classique applique le taux
        supérieur à la totalité et produit un saut à chaque seuil.
        """
        for borne in (60000.0, 150000.0, 250000.0, 500000.0):
            with self.subTest(borne=borne):
                avant = self._simulateur(borne - 1.0).res_its
                apres = self._simulateur(borne + 1.0).res_its
                self.assertLess(
                    apres - avant, 1.0,
                    "Saut d'impôt au seuil de %s : le barème n'est pas "
                    "appliqué par tranches." % borne)

    def test_l_impot_ne_decroit_jamais(self):
        precedent = -1.0
        for brut in range(0, 900001, 25000):
            impot = self._simulateur(float(brut)).res_its
            self.assertGreaterEqual(impot, precedent)
            precedent = impot

    def test_le_net_reste_inferieur_au_brut(self):
        for brut in (50000.0, 250000.0, 600000.0, 2000000.0):
            with self.subTest(brut=brut):
                simu = self._simulateur(brut)
                self.assertLess(simu.res_net, brut)
                self.assertGreater(simu.res_net, 0.0)

    def test_les_salaires_reels_de_la_reprise(self):
        """Les deux extrêmes du fichier de reprise passent le barème."""
        for brut, cnss, impot in ((201683.0, 7261.0, 16752.0),
                                  (499154.0, 17969.0, 71339.0)):
            with self.subTest(brut=brut):
                simu = self._simulateur(brut)
                self.assertAlmostEqual(simu.res_cnss_sal, cnss, delta=1.0)
                self.assertAlmostEqual(simu.res_its, impot, delta=1.0)

    # ------------------------------------------------------------------
    # Ce qu'un écran sans mois ni transport ne peut pas montrer
    # ------------------------------------------------------------------
    def test_la_redevance_tombe_en_mars_et_en_juin(self):
        """Deux mois de l'année portent une retenue de plus.

        Un convertisseur sans mois de référence l'ignore et annonce, deux
        fois par an, un net supérieur à celui qui sera versé.
        """
        janvier = self._simulateur(600000.0, date_reference='2026-01-31')
        mars = self._simulateur(600000.0, date_reference='2026-03-31')
        juin = self._simulateur(600000.0, date_reference='2026-06-30')
        self.assertAlmostEqual(janvier.res_srtb, 0.0, places=2)
        self.assertGreater(mars.res_srtb, 0.0)
        self.assertGreater(juin.res_srtb, 0.0)
        self.assertAlmostEqual(mars.res_net, janvier.res_net - mars.res_srtb,
                               places=0)

    def test_le_transport_exonere_allege_les_retenues(self):
        """Le plafond de transport, s'il est saisi, change le net.

        Livré à 0, il ne change rien. Un convertisseur qui ne le propose pas
        donne le bon chiffre tant que la société ne l'a pas paramétré, et le
        mauvais le lendemain du jour où elle le fait.
        """
        self.company.bj_transport_exempt_ceiling = 0.0
        sans = self._simulateur(570000.0, prime_transport=30000.0)
        net_sans = sans.res_net
        self.company.bj_transport_exempt_ceiling = 30000.0
        avec = self._simulateur(570000.0, prime_transport=30000.0)
        try:
            self.assertGreater(
                avec.res_net, net_sans,
                "Exonérer le transport doit augmenter le net.")
            self.assertAlmostEqual(avec.res_transport_exonere, 30000.0,
                                   places=0)
        finally:
            self.company.bj_transport_exempt_ceiling = 0.0

    def test_le_cout_employeur_depasse_largement_le_brut(self):
        """Ce qu'un écran limité aux retenues salariales ne dit pas."""
        simu = self._simulateur(600000.0)
        self.assertGreater(simu.res_charges_pat, 0.0)
        self.assertAlmostEqual(
            simu.res_cout_employeur, simu.res_brut + simu.res_charges_pat,
            places=0)


@tagged('post_install', '-at_install')
class TestDetailParTranche(BeninPayrollCommon):
    """Le tableau qui montre d'ou vient l'impot."""

    def _simulateur(self, montant, **valeurs):
        vals = {
            'company_id': self.company.id,
            'sens': 'brut_net',
            'date_reference': '2026-01-31',
            'montant': montant,
        }
        vals.update(valeurs)
        return self.env['benin.salary.simulator'].create(vals)

    def test_le_tableau_est_rendu(self):
        simu = self._simulateur(600000.0)
        self.assertTrue(simu.res_its_detail)
        self.assertIn("<table", simu.res_its_detail)

    def test_les_cinq_tranches_y_figurent(self):
        simu = self._simulateur(600000.0)
        # Cinq lignes de corps, plus l'en-tete et le pied.
        self.assertEqual(simu.res_its_detail.count("<tr>"), 5)

    def test_les_montants_du_cas_de_controle_y_sont(self):
        """Sur 600 000, les cinq impots partiels doivent apparaitre."""
        simu = self._simulateur(600000.0)
        detail = simu.res_its_detail.replace("\u202f", " ")
        for montant in ("9 000", "15 000", "47 500", "30 000", "101 500"):
            with self.subTest(montant=montant):
                self.assertIn(montant, detail)

    def test_le_tableau_suit_le_bareme_de_la_societe(self):
        """Modifier un taux doit changer le tableau, pas seulement le total."""
        terminale = self.company.bj_its_bracket_ids.filtered('is_last')
        avant = self._simulateur(600000.0).res_its_detail
        terminale.rate = 35.0
        apres = self._simulateur(600000.0).res_its_detail
        self.assertNotEqual(avant, apres)
        self.assertIn("35", apres.replace("\u202f", " "))

    def test_une_assiette_nulle_ne_casse_pas_le_tableau(self):
        simu = self._simulateur(0.0)
        self.assertIn("<table", simu.res_its_detail)

    def test_l_ecart_notable_ne_sert_que_du_net_vers_le_brut(self):
        """La vue s'appuie dessus : abs() n'existe pas cote client."""
        self.assertFalse(self._simulateur(600000.0).res_ecart_notable)
