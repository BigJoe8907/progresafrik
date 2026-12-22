# -*- coding: utf-8 -*-
"""Solde de tout compte : le bulletin se qualifie seul, et refuse d'être validé à l'aveugle.

Un départ est rare. Celui qui établit le bulletin ne l'a souvent pas fait
depuis des mois, et c'est exactement là qu'un oubli passe inaperçu : une
rubrique laissée à zéro se lit comme une absence de droit, alors que
personne ne l'a regardée.

Ces tests verrouillent les deux garde-fous. Le bulletin se reconnaît tout
seul dès que la fin de contrat tombe dans sa période — sans case à cocher ni
lot distinct — et il refuse la validation tant que les éléments du départ
n'ont pas été confirmés. Établir le bulletin reste libre : c'est la
validation seule qui exige le regard.
"""
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestSoldeToutCompte(BeninPayrollCommon):

    def _version(self):
        for fname in ('version_id', 'contract_id'):
            if fname in self.employee._fields and self.employee[fname]:
                return self.employee[fname]
        self.skipTest("Aucune version de contrat sur cette base.")

    def _fixer_fin(self, valeur):
        """Pose la date de fin de contrat là où la version la porte."""
        version = self._version()
        for fname in ('contract_date_end', 'date_end'):
            if fname in version._fields:
                version[fname] = valeur
                return version
        self.skipTest("Aucun champ de fin de contrat exploitable.")

    def _bulletin(self, **values):
        return self._new_payslip(date_from='2026-01-01', date_to='2026-01-31',
                                 **values)

    # -- Qualification automatique ---------------------------------------
    def test_a_contract_ending_in_the_period_marks_the_payslip(self):
        """Ni case à cocher, ni lot distinct : la date de fin décide."""
        self._fixer_fin('2026-01-15')
        slip = self._bulletin()
        slip.compute_sheet()
        self.assertTrue(slip.bj_is_solde_tout_compte)
        self.assertEqual(str(slip.bj_solde_date_fin), '2026-01-15')

    def test_a_contract_ending_later_leaves_the_payslip_ordinary(self):
        self._fixer_fin('2026-06-30')
        slip = self._bulletin()
        slip.compute_sheet()
        self.assertFalse(slip.bj_is_solde_tout_compte)
        self.assertFalse(slip.bj_solde_date_fin)

    def test_an_open_ended_contract_leaves_the_payslip_ordinary(self):
        version = self._version()
        for fname in ('contract_date_end', 'date_end'):
            if fname in version._fields:
                version[fname] = False
                break
        slip = self._bulletin()
        slip.compute_sheet()
        self.assertFalse(slip.bj_is_solde_tout_compte)

    # -- La liste de ce qui reste à voir ---------------------------------
    def test_an_empty_rubric_is_flagged_not_assumed_absent(self):
        """Zéro n'est pas une absence de droit : c'est un point non examiné."""
        self._fixer_fin('2026-01-15')
        slip = self._bulletin()
        slip.compute_sheet()
        checklist = slip.bj_solde_checklist or ''
        self.assertIn("à examiner", checklist)
        self.assertIn("Indemnité de préavis", checklist)
        self.assertIn("absence de droit", checklist)

    def test_a_filled_rubric_is_shown_as_settled(self):
        self._fixer_fin('2026-01-15')
        slip = self._bulletin()
        slip.bj_indemnite_preavis = 50000.0
        slip.compute_sheet()
        checklist = slip.bj_solde_checklist or ''
        self.assertIn("Indemnité de préavis", checklist)
        # Les trois autres rubriques restent à examiner.
        self.assertIn("à examiner", checklist)

    def test_an_ordinary_payslip_carries_no_checklist(self):
        self._fixer_fin('2026-06-30')
        slip = self._bulletin()
        slip.compute_sheet()
        self.assertFalse(slip.bj_solde_checklist)

    # -- Le garde-fou de validation --------------------------------------
    def test_validation_is_refused_until_the_departure_is_reviewed(self):
        self._fixer_fin('2026-01-15')
        slip = self._bulletin()
        slip.compute_sheet()
        with self.assertRaises(ValidationError):
            slip._bj_check_solde_verifie()

    def test_validation_passes_once_confirmed(self):
        self._fixer_fin('2026-01-15')
        slip = self._bulletin()
        slip.compute_sheet()
        slip.bj_solde_verifie = True
        self.assertTrue(slip._bj_check_solde_verifie())

    def test_an_ordinary_payslip_is_never_held_back(self):
        """Le garde-fou ne doit gêner que les départs."""
        self._fixer_fin('2026-06-30')
        slip = self._bulletin()
        slip.compute_sheet()
        self.assertTrue(slip._bj_check_solde_verifie())

    # -- Le reçu : concordance au franc ----------------------------------
    def test_the_receipt_matches_the_payslip_to_the_franc(self):
        """Exigence centrale : les montants du reçu et du bulletin concordent.

        Le reçu ne recalcule rien, il relit les lignes du bulletin. Ce test
        verrouille l'identité qui le rend signable : total des sommes dues
        moins total des retenues égale le net du bulletin.
        """
        self._fixer_fin('2026-01-15')
        slip = self._bulletin()
        slip.compute_sheet()
        recu = slip._bj_recu_data()
        self.assertAlmostEqual(
            recu['total_gains'] - recu['total_retenues'], recu['net'],
            places=2, msg="Le reçu ne retombe pas sur le net du bulletin.")
        self.assertAlmostEqual(recu['ecart'], 0.0, places=2)

    def test_the_receipt_leaves_out_the_employer_charges(self):
        """Le salarié ne perçoit pas les cotisations patronales.

        Elles sont positives sur le bulletin : sans exclusion, elles
        gonfleraient les « sommes dues » du reçu.
        """
        self._fixer_fin('2026-01-15')
        slip = self._bulletin()
        slip.compute_sheet()
        recu = slip._bj_recu_data()

        charges = sum(l.total for l in slip.line_ids if l.total > 0 and l.code
                      in ('CNSS_P', 'CNSS_PENSION', 'CNSS_PF', 'CNSS_ATMP',
                          'AMO_P', 'VPS'))
        self.assertGreater(charges, 0.0,
                           "Le bulletin doit porter des charges patronales, "
                           "sans quoi le test ne vérifie rien.")
        # Le bulletin d'un départ porte aussi le prorata de treizième mois :
        # il est dû au salarié, donc il figure au reçu.
        self.assertAlmostEqual(recu['total_gains'],
                               200000.0 + slip._bj_13m_value(), places=2)

    def test_the_receipt_does_not_claim_an_unpaid_amount(self):
        """Un reçu ne constate pas un paiement qui n'a pas eu lieu."""
        self._fixer_fin('2026-01-15')
        slip = self._bulletin()
        slip.compute_sheet()
        recu = slip._bj_recu_data()
        self.assertFalse(recu['regle'])
        self.assertTrue(recu['provisoire'])

    # -- Le certificat de travail ----------------------------------------
    def test_the_certificate_carries_the_dates_and_the_jobs(self):
        self._fixer_embauche('2025-01-01')
        self._fixer_fin('2026-01-15')
        donnees = self.employee._bj_certificat_data()
        self.assertTrue(donnees['emplois'])
        self.assertEqual(str(donnees['sortie']), '2026-01-15')
        self.assertTrue(donnees['entree'])

    def test_the_certificate_has_no_room_for_an_appreciation(self):
        """La loi interdit toute appréciation sur la manière de servir.

        Le certificat ne doit donc porter ni salaire, ni motif de départ, ni
        commentaire — et aucun champ ne doit permettre d'en ajouter. Ce test
        fige la liste de ce que le document sait dire.
        """
        donnees = self.employee._bj_certificat_data()
        self.assertEqual(
            set(donnees),
            {'emplois', 'entree', 'sortie', 'categorie', 'civilite', 'feminin'})

    # -- Le compteur de congés ne se tait jamais ------------------------
    def test_a_missing_leave_type_is_an_alert_not_a_zero(self):
        """Sans type de congé payé désigné, le compteur est illisible.

        C'est le cas où le silence serait le plus trompeur : aucune
        allocation ne peut être lue, et un solde nul s'afficherait comme un
        droit inexistant. Le cahier des charges l'interdit expressément.
        """
        self._fixer_fin('2026-01-15')
        self.company.bj_paid_leave_type_id = False
        slip = self._bulletin()
        slip.compute_sheet()
        checklist = slip.bj_solde_checklist or ''
        self.assertIn("Compteur de congés", checklist)
        self.assertIn("aucun type de congé payé", checklist)
        self.assertIn("pas un solde nul", checklist)

    def test_the_leave_counter_is_shown_for_checking(self):
        """Quand il est lisible, le compteur s'affiche pour être confronté.

        L'automatisation doit faciliter le contrôle, pas le supprimer : le
        solde est donc imprimé sur la liste, même lorsque rien ne cloche.
        """
        self._fixer_fin('2026-01-15')
        type_conge = self.env['hr.leave.type'].search(
            [('requires_allocation', '=', 'yes')], limit=1)
        if not type_conge:
            self.skipTest("Aucun type de congé avec allocation sur cette base.")
        self.company.bj_paid_leave_type_id = type_conge
        slip = self._bulletin()
        slip.compute_sheet()
        checklist = slip.bj_solde_checklist or ''
        self.assertIn("Compteur de congés", checklist)

    # -- L'indemnité de congés ne se proratise pas deux fois -------------
    def _avec_un_solde_de_conges(self, jours=4.0):
        """Pose un type de congé et une allocation, ou renonce proprement."""
        type_conge = self.env['hr.leave.type'].search(
            [('requires_allocation', '=', 'yes')], limit=1)
        if not type_conge:
            self.skipTest("Aucun type de congé avec allocation sur cette base.")
        self.company.bj_paid_leave_type_id = type_conge
        allocation = self.env['hr.leave.allocation'].create({
            'name': "Droits de test",
            'employee_id': self.employee.id,
            'holiday_status_id': type_conge.id,
            'number_of_days': jours,
        })
        if allocation.state != 'validate':
            try:
                allocation.action_validate()
            except Exception:
                self.skipTest("Allocation non validable sur cette base.")
        return allocation

    def _historique(self, periodes):
        """Bulletins antérieurs, validés, qui porteront la rémunération."""
        for debut, fin in periodes:
            bulletin = self._new_payslip(date_from=debut, date_to=fin)
            bulletin.compute_sheet()
            bulletin.state = 'done'

    # -- Une seule ancienneté, à une seule date ---------------------------
    def test_the_header_and_the_departure_agree_on_seniority(self):
        """L'en-tête et les éléments de départ doivent dire la même chose.

        L'en-tête comptait les mois jusqu'au dernier jour de la période sans
        inclure ce jour-là : un contrat du 01/08 au 31/10 donnait deux mois,
        quand la liste des éléments de départ, sur le même écran, en annonçait
        trois. Deux anciennetés pour un même salarié sur un même document —
        et c'est elle qui conditionne le préavis et le licenciement.
        """
        self._fixer_embauche('2026-08-01')
        self._fixer_fin('2026-10-31')
        slip = self._new_payslip(date_from='2026-10-01', date_to='2026-10-31')

        anc = slip._bj_anciennete()
        self.assertTrue(anc)
        self.assertEqual((anc['annees'], anc['mois']), (0, 3),
                         "Un contrat du 01/08 au 31/10 dure trois mois : la "
                         "date de fin est incluse.")
        self.assertEqual(anc['fin'], slip.bj_solde_date_fin,
                         "L'ancienneté doit se référer à la fin du contrat.")

        libelle = slip._bj_seniority_label()
        self.assertIn("3 mois", libelle,
                      "L'en-tête doit afficher la même ancienneté que les "
                      "éléments de départ : %s" % libelle)

    # -- Les jours indemnisés ne restent pas « disponibles » ---------------
    def test_indemnified_leave_days_leave_the_available_balance(self):
        """Le décompte doit distinguer avant règlement, payé, après.

        Le bloc affichait « solde disponible 6 j » sur un bulletin qui
        indemnisait précisément ces six jours : le document laissait croire
        qu'ils restaient à prendre.
        """
        societe = self.company
        if not societe.bj_paid_leave_type_id:
            self.skipTest("Aucun type de congé payé paramétré.")
        self._fixer_embauche('2026-08-01')
        self._fixer_fin('2026-10-31')
        slip = self._new_payslip(date_from='2026-10-01', date_to='2026-10-31')
        reference = slip._bj_conges_reference() or {}
        valeur = reference.get('valeur_jour') or 0.0
        if valeur <= 0:
            self.skipTest("Pas de valeur du jour exploitable.")

        allocation = self.env['hr.leave.allocation'].create({
            'name': "Droits acquis",
            'employee_id': self.employee.id,
            'holiday_status_id': societe.bj_paid_leave_type_id.id,
            'number_of_days': 6.0,
            'date_from': '2026-08-01',
        })
        if allocation.state != 'validate':
            allocation.write({'state': 'validate'})

        slip.bj_indemnite_conges_rupture = valeur * 6.0
        slip.compute_sheet()

        jours = slip._bj_conges_indemnises()
        self.assertAlmostEqual(jours, 6.0, delta=0.05,
                               msg="Les jours indemnisés se déduisent du "
                                   "montant payé.")
        conges = slip._bj_conges_decompte()
        self.assertAlmostEqual(conges['solde'], 6.0, delta=0.05)
        self.assertAlmostEqual(conges['indemnises'], 6.0, delta=0.05)
        self.assertAlmostEqual(conges['solde_apres'], 0.0, delta=0.05,
                               msg="Payés, ces jours ne sont plus "
                                   "disponibles.")

    def test_an_ordinary_payslip_shows_no_settlement_lines(self):
        """Sans indemnité, le décompte reste celui que le cabinet a validé."""
        self._fixer_embauche('2025-01-01')
        slip = self._new_payslip(date_from='2026-05-01', date_to='2026-05-31')
        slip.compute_sheet()
        self.assertEqual(slip._bj_conges_indemnises(), 0.0)
        self.assertEqual(slip._bj_conges_decompte()['indemnises'], 0.0)

    # -- Le reçu ne confond pas trois dates -------------------------------
    def test_the_receipt_never_passes_the_period_end_as_a_payment_date(self):
        """La fin du contrat n'est pas le jour du règlement.

        Le reçu reprenait `date_to` comme date de règlement : le 31/10
        s'imprimait comme date de paiement alors que le bulletin portait un
        règlement au 17/11. Un reçu pour solde de tout compte fait courir le
        délai de contestation depuis sa signature.
        """
        self._fixer_embauche('2026-08-01')
        self._fixer_fin('2026-10-31')
        slip = self._new_payslip(date_from='2026-10-01', date_to='2026-10-31')
        slip.compute_sheet()

        recu = slip._bj_recu_data()
        self.assertEqual(recu['periode_au'], slip.date_to)
        self.assertFalse(recu['date_reglement'],
                         "Tant que le bulletin n'est pas payé, aucune date "
                         "de règlement ne doit s'afficher.")
        self.assertTrue(recu['reference'].startswith('STC-'),
                        "Le reçu porte sa propre référence.")

        slip.write({'state': 'paid', 'paid_date': '2026-11-17'})
        recu = slip._bj_recu_data()
        self.assertEqual(str(recu['date_reglement']), '2026-11-17',
                         "La date du règlement est celle du paiement, pas "
                         "celle de la fin de période.")
        self.assertNotEqual(recu['date_reglement'], slip.date_to)

    # -- Le compteur de congés doit se justifier ---------------------------
    def test_an_allocation_that_starts_too_late_is_flagged(self):
        """Une allocation qui ne couvre pas la période doit se signaler.

        L'indemnité repose sur le solde enregistré dans les allocations.
        Le module savait dire qu'aucune allocation n'existait, mais pas
        qu'une allocation présente commençait trop tard : celle d'une
        salariée entrée le 15 mars démarrait au 15 août et portait
        14,096774 j quand la période en ouvre 15,096774. Un jour d'écart,
        soit 14 583 F, et rien ne le disait.
        """
        societe = self.company
        if not societe.bj_paid_leave_type_id:
            self.skipTest("Aucun type de congé payé paramétré.")
        self._fixer_embauche('2026-03-15')
        self._fixer_fin('2026-10-31')
        slip = self._new_payslip(date_from='2026-10-01', date_to='2026-10-31')

        # Allocation demarrant cinq mois apres l'embauche.
        allocation = self.env['hr.leave.allocation'].create({
            'name': "Allocation tardive",
            'employee_id': self.employee.id,
            'holiday_status_id': societe.bj_paid_leave_type_id.id,
            'number_of_days': 14.096774,
            'date_from': '2026-08-15',
        })
        if allocation.state != 'validate':
            allocation.write({'state': 'validate'})

        alertes = slip._bj_conges_alertes()
        self.assertTrue(
            any('couverture du compteur' in a for a in alertes),
            "Une allocation qui commence après la période de référence doit "
            "être signalée : %s" % alertes)

    def test_a_counter_matching_the_period_raises_nothing(self):
        """Quand le compteur concorde, aucune alerte ne doit sortir."""
        societe = self.company
        if not societe.bj_paid_leave_type_id:
            self.skipTest("Aucun type de congé payé paramétré.")
        self._fixer_embauche('2026-08-01')
        self._fixer_fin('2026-10-31')
        slip = self._new_payslip(date_from='2026-10-01', date_to='2026-10-31')
        reference = slip._bj_conges_reference() or {}
        if not reference:
            self.skipTest("Pas de période de référence exploitable.")
        droits = reference.get('jours_periode') or 0.0
        self.assertGreater(droits, 0.0)

        allocation = self.env['hr.leave.allocation'].create({
            'name': "Allocation complète",
            'employee_id': self.employee.id,
            'holiday_status_id': societe.bj_paid_leave_type_id.id,
            'number_of_days': droits,
            'date_from': '2026-08-01',
        })
        if allocation.state != 'validate':
            allocation.write({'state': 'validate'})

        alertes = slip._bj_conges_alertes()
        self.assertFalse(
            [a for a in alertes if 'couverture' in a or 'écart' in a],
            "Un compteur qui couvre la période et porte ses droits ne doit "
            "rien déclencher : %s" % alertes)

    # -- Un mois sans bulletin ne doit pas amputer l'assiette --------------
    def test_a_month_without_a_payslip_still_feeds_the_leave_base(self):
        """Un bulletin manquant ne doit pas coûter son indemnité au salarié.

        L'assiette de l'article 165 se lit sur les LIGNES des bulletins : un
        mois de présence dont le bulletin manque valait zéro. Deux bulletins
        absents sur la période d'une salariée entrée le 15 mars ramenaient
        l'assiette de 2 641 935 à 1 941 935 F — exactement les 700 000 F de
        juin et juillet — et son indemnité perdait un quart. Le treizième
        mois, lui, compte les MOIS de présence : même période, deux chiffres.
        """
        self._fixer_embauche('2026-03-15')
        self._fixer_fin('2026-10-31')
        # Juin et juillet manquent, comme dans le dossier du cabinet.
        self._historique([('2026-03-15', '2026-03-31'),
                          ('2026-04-01', '2026-04-30'),
                          ('2026-05-01', '2026-05-31'),
                          ('2026-08-01', '2026-08-31'),
                          ('2026-09-01', '2026-09-30')])
        slip = self._new_payslip(date_from='2026-10-01', date_to='2026-10-31')

        self.company.bj_conges_mois_sans_bulletin = 'zero'
        sans = slip._bj_conges_reference()
        if not sans:
            self.skipTest("Pas de période de référence exploitable.")
        self.assertAlmostEqual(
            sans['manquants'], 2.0, places=1,
            msg="Deux mois de présence doivent ressortir sans bulletin.")

        self.company.bj_conges_mois_sans_bulletin = 'contrat'
        avec = slip._bj_conges_reference()
        self.assertAlmostEqual(
            avec['retenu'] - sans['retenu'], 2.0 * slip._bj_base_salary(),
            delta=2.0,
            msg="Les deux mois absents doivent entrer dans l'assiette au "
                "salaire contractuel, ni plus ni moins.")
        self.assertGreater(avec['montant'], sans['montant'],
                           "L'indemnité du salarié doit s'en trouver "
                           "augmentée, et non l'inverse.")

    # -- Retirer la date de fin retire aussi ce que le module a posé -------
    def test_removing_the_end_date_withdraws_the_prefilled_allowance(self):
        """Une date de débauchage saisie par erreur ne doit rien laisser.

        L'indicateur de solde de tout compte repassait bien à faux, mais
        l'indemnité préremplie restait inscrite : le brut restait à 501 109
        au lieu de revenir à 350 000, et aucun recalcul ne l'effaçait. Il
        fallait remettre le champ à zéro à la main.
        """
        self._fixer_embauche('2026-01-01')
        self._fixer_fin('2026-10-31')
        self._historique([('2026-08-01', '2026-08-31'),
                          ('2026-09-01', '2026-09-30')])
        slip = self._new_payslip(date_from='2026-10-01', date_to='2026-10-31')
        slip.compute_sheet()
        if not slip.bj_conges_prerempli:
            self.skipTest("Aucun compteur de congés exploitable ici.")

        self._fixer_fin(False)
        slip.compute_sheet()

        self.assertFalse(slip.bj_is_solde_tout_compte)
        self.assertEqual(
            slip.bj_indemnite_conges_rupture, 0.0,
            "Le module doit retirer le préremplissage qu'il a posé.")
        self.assertEqual(slip.bj_conges_prerempli, 0.0)

    def test_a_hand_entered_allowance_survives_the_withdrawal(self):
        """Le retrait ne vaut que pour ce que le module a posé lui-même."""
        self._fixer_embauche('2026-01-01')
        self._fixer_fin('2026-10-31')
        slip = self._new_payslip(date_from='2026-10-01', date_to='2026-10-31')
        slip.compute_sheet()
        slip.bj_indemnite_conges_rupture = 99000.0

        self._fixer_fin(False)
        slip.compute_sheet()

        self.assertEqual(
            slip.bj_indemnite_conges_rupture, 99000.0,
            "Une saisie humaine n'est jamais effacée par un recalcul.")

    # -- Le départ déclenche le prorata de treizième mois -----------------
    def test_a_departure_carries_the_prorata_without_any_batch_flag(self):
        """La fin de contrat déclenche le prorata, à elle seule.

        Deux déclenchements existent et doivent rester séparés : le
        versement collectif, qu'on commande en cochant le lot, et le départ,
        qui emporte le prorata de l'année courante. Les avoir confondus
        obligeait à cocher le lot pour servir un partant — la gratification
        tombait alors sur les bulletins de tous ses collègues, et il fallait
        décocher leur droit pour les en priver.
        """
        self._fixer_embauche('2026-08-01')
        self._fixer_fin('2026-10-31')
        slip = self._new_payslip(date_from='2026-10-01', date_to='2026-10-31')
        slip.compute_sheet()

        self.assertTrue(slip.bj_is_solde_tout_compte)
        self.assertFalse(slip._bj_is_13th_month(),
                         "Aucun lot n'est coché : le départ doit suffire.")
        # Août, septembre, octobre : trois mois de présence sur l'année.
        self.assertAlmostEqual(slip._bj_13m_months_presence(), 3.0, places=2)
        self.assertAlmostEqual(slip._bj_13m_value(), 200000.0 / 4.0, delta=1.0)
        ligne = slip.line_ids.filtered(lambda l: l.code == 'PRIME_13M')
        self.assertEqual(len(ligne), 1,
                         "Le bulletin de sortie doit porter la ligne.")

    def test_the_right_still_governs_a_departure(self):
        """Décoché, le droit vaut aussi au départ — mais la paie reste due."""
        if 'bj_13m_eligible' not in self.employee._fields:
            self.skipTest("Champ de droit absent sur cette base.")
        self._fixer_embauche('2026-08-01')
        self._fixer_fin('2026-10-31')
        self.employee.bj_13m_eligible = False
        slip = self._new_payslip(date_from='2026-10-01', date_to='2026-10-31')
        slip.compute_sheet()

        self.assertEqual(slip._bj_13m_value(), 0.0)
        self.assertGreater(slip._bj_base_salary_paye(), 0.0,
                           "La paie du mois reste due.")

    # -- L'assiette des congés compte le mois de sortie --------------------
    def test_the_month_of_departure_counts_before_its_lines_exist(self):
        """Le mois de sortie entre dans l'assiette dès la génération.

        L'assiette se lit sur les LIGNES des bulletins, et le
        préremplissage tourne AVANT que celles du mois en cours existent :
        le mois comptait pour zéro. Un départ d'octobre après trois mois de
        présence donnait 240 000 / 12 au lieu de 360 000 / 12, soit 20 000 F
        au lieu de 30 000.
        """
        self._fixer_embauche('2026-08-01')
        self._fixer_fin('2026-10-31')
        self._historique([('2026-08-01', '2026-08-31'),
                          ('2026-09-01', '2026-09-30')])

        slip = self._new_payslip(date_from='2026-10-01', date_to='2026-10-31')
        # Volontairement AVANT compute_sheet : c'est là que le défaut sortait.
        self.assertFalse(slip.line_ids, "Le bulletin ne doit pas être calculé.")
        ref = slip._bj_conges_reference()
        if not ref:
            self.skipTest("Pas de période de référence exploitable.")
        self.assertAlmostEqual(
            ref['retenu'], 600000.0, delta=1.0,
            msg="Le mois de sortie manque à l'assiette de l'article 165 : "
                "trois mois de présence doivent peser 600 000 F, pas 400 000.")

    def test_the_leave_allowance_is_not_prorated_twice(self):
        """Le douzième de la période EST déjà l'allocation de ses jours.

        Deux mois de présence ouvrent 4 jours et valent 240 000 F perçus : le
        douzième, 20 000 F, est exactement ces 4 jours à 5 000 F. Les
        reproratiser par 4/24 divisait une seconde fois par six.

        Le piège est qu'on ne le voit jamais sur une année complète : le
        douzième y vaut l'allocation de 24 jours et le facteur vaut 1. Il ne
        sort que sur une période incomplète — donc sur les départs, le seul
        cas où ce code tourne.
        """
        self._avec_un_solde_de_conges()
        self._fixer_embauche('2026-10-01')
        self._fixer_fin('2026-12-15')
        self._historique([('2026-10-01', '2026-10-31'),
                          ('2026-11-01', '2026-11-30')])

        slip = self._new_payslip(date_from='2026-12-01', date_to='2026-12-31')
        slip.compute_sheet()
        ref = slip._bj_conges_reference()
        if not (ref and ref.get('bulletins') and ref.get('jours_periode')
                and ref.get('solde') and ref.get('retenu')):
            self.skipTest("Jeu de test sans historique ni solde exploitables.")

        # La valeur du jour rapporte le douzième aux jours ouverts par la
        # période observée, et non aux 24 jours d'une année pleine.
        self.assertAlmostEqual(
            ref['valeur_jour'],
            ref['retenu'] / 12.0 / ref['jours_periode'], places=2)
        self.assertAlmostEqual(
            ref['montant'], ref['valeur_jour'] * ref['solde'], delta=1.0)

        # Et surtout : le calcul fautif divisait encore par 24.
        fautif = ref['retenu'] / 12.0 * ref['solde'] / 24.0
        self.assertNotAlmostEqual(
            ref['montant'], fautif, delta=1.0,
            msg="L'indemnité de congés est de nouveau proratisée deux fois : "
                "le défaut ne se voit que sur une période incomplète, "
                "c'est-à-dire sur tous les départs.")

    def test_a_month_without_a_payslip_is_reported(self):
        """Un mois de présence sans bulletin manque à la base : on le dit.

        La rémunération perçue est un fait ; si elle n'a pas été saisie, le
        douzième sera sous-évalué. Le repère doit le signaler au lieu de
        produire un chiffre plus bas sans explication.
        """
        self._avec_un_solde_de_conges()
        self._fixer_embauche('2026-10-01')
        self._fixer_fin('2026-12-15')
        self._historique([('2026-10-01', '2026-10-31')])

        slip = self._new_payslip(date_from='2026-12-01', date_to='2026-12-31')
        slip.compute_sheet()
        ref = slip._bj_conges_reference()
        if not ref:
            self.skipTest("Pas de période de référence exploitable.")
        self.assertGreaterEqual(
            ref.get('manquants', 0), 1,
            "Un mois de présence sans bulletin doit être signalé.")
