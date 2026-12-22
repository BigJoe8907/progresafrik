# -*- coding: utf-8 -*-
import base64
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from .common import AUJOURDHUI, AVANT, LUNDI, TresorerieCase


@tagged('post_install', '-at_install', 'plan_tresorerie')
class TestEvolutions(TresorerieCase):
    """Arbitrage, validation a paliers, delegation, seuils par periode,
    regles de priorite, horizon, delais clients et controles."""

    def setUp(self):
        super().setUp()
        self.config.write({'seuil_alerte': 0})

    # ------------------------------------------------------------------
    # Outils
    # ------------------------------------------------------------------
    def _saisie(self, auteur, montant, nom='Depense'):
        piece = self.env['ir.attachment'].with_user(auteur).create({
            'name': 'devis.pdf', 'datas': base64.b64encode(b'%PDF-1.4')})
        saisie = self.env['tresorerie.saisie'].with_user(auteur).create({
            'name': nom, 'nature': 'formation', 'sens': 'sortie',
            'montant': montant, 'date': AUJOURDHUI + timedelta(days=3),
            'rubrique_id': self.env.ref(
                'plan_tresorerie.rubrique_autres_decaissements').id,
            'priorite': 'p3',
            'justificatif_ids': [Command.set(piece.ids)],
        })
        saisie.action_soumettre()
        return saisie

    def _facture_client(self, partner, montant, jour, echeance):
        facture = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': partner.id,
            'invoice_date': jour,
            'date': jour,
            'invoice_date_due': echeance,
            'invoice_line_ids': [Command.create({
                'name': 'vente', 'quantity': 1, 'price_unit': montant,
                'tax_ids': [Command.clear()]})],
        })
        facture.action_post()
        return facture

    def _payer(self, facture, jour):
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=facture.ids).create({
                'payment_date': jour,
                'journal_id': self.banque_journal.id,
            })._create_payments()

    def _ctx(self, record):
        return record.with_context(tresorerie_aujourdhui=AUJOURDHUI)

    # ------------------------------------------------------------------
    # Arbitrage
    # ------------------------------------------------------------------
    def test_report_par_assistant_de_selection(self):
        """Le RAF propose un report d'une semaine : il en voit l'effet,
        l'enregistre ; la direction le valide depuis la liste."""
        self._alimenter(self.banque_compte, 200000)
        fournisseur = self.env['res.partner'].create({'name': 'Emballages'})
        facture = self._facture(fournisseur, 300000,
                                echeance=AUJOURDHUI + timedelta(days=2))
        plan = self._plan()
        self.assertEqual(plan.tension_date, AUJOURDHUI + timedelta(days=2))
        flux = self._flux_de(plan, facture)
        self.assertTrue(flux.reportable)

        wizard = self._ctx(self.env['tresorerie.report.wizard']).with_user(
            self.raf).with_context(tresorerie_flux_ids=flux.ids).create({})
        self.assertEqual(len(wizard.ligne_ids), 1)
        ligne = wizard.ligne_ids
        self.assertEqual(ligne.nouvelle_date,
                         AUJOURDHUI + timedelta(days=9))
        self.assertTrue(ligne.au_dela_echeance)
        self.assertFalse(wizard.peut_valider)
        wizard.action_simuler()
        self.assertEqual(wizard.avant_tension,
                         AUJOURDHUI + timedelta(days=2))
        self.assertEqual(wizard.apres_tension,
                         AUJOURDHUI + timedelta(days=9))
        # La simulation n'a rien enregistre.
        self.assertFalse(facture.tresorerie_date_proposee)
        self.assertEqual(self._flux_de(plan, facture).date,
                         AUJOURDHUI + timedelta(days=2))

        with self.assertRaises(UserError):
            wizard.write({'valider': True})
            wizard.action_appliquer()
        wizard.write({'valider': False, 'motif': 'Accord telephonique'})
        wizard.action_appliquer()
        self.assertEqual(facture.tresorerie_date_proposee,
                         AUJOURDHUI + timedelta(days=9))
        flux = self._flux_de(plan, facture)
        self.assertEqual(flux.date, AUJOURDHUI + timedelta(days=2),
                         "Report non valide : echeance maintenue")
        self.assertEqual(flux.statut_report, 'propose')

        with self.assertRaises(UserError):
            flux.with_user(self.raf).action_valider_reports()
        self._ctx(flux).with_user(self.directeur).action_valider_reports()
        self.assertTrue(facture.tresorerie_report_valide)
        flux = self._flux_de(plan, facture)
        self.assertEqual(flux.date, AUJOURDHUI + timedelta(days=9))
        self.assertEqual(flux.statut_report, 'valide')

        self._ctx(flux).with_user(self.raf).action_retirer_report()
        self.assertFalse(facture.tresorerie_date_proposee)
        self.assertEqual(self._flux_de(plan, facture).date,
                         AUJOURDHUI + timedelta(days=2))

    def test_assistant_arbitrage(self):
        """Tension le 19/12 ; un client paie le 28/12. L'assistant decale
        le paiement P3 au 28/12, jamais le P1."""
        self._alimenter(self.banque_compte, 1000000)
        differable = self.env['res.partner'].create(
            {'name': 'Agence pub', 'tresorerie_priorite': 'p3'})
        courant = self.env['res.partner'].create({'name': 'Farine SA'})
        impots = self.env['res.partner'].create(
            {'name': 'Impots', 'tresorerie_priorite': 'p1'})
        client = self.env['res.partner'].create({'name': 'Grossiste'})
        pub = self._facture(differable, 800000,
                            echeance=AUJOURDHUI + timedelta(days=2))
        self._facture(courant, 500000,
                      echeance=AUJOURDHUI + timedelta(days=3))
        impot = self._facture(impots, 100000,
                              echeance=AUJOURDHUI + timedelta(days=1))
        self._facture_client(client, 1000000, AUJOURDHUI,
                             AUJOURDHUI + timedelta(days=12))
        plan = self._plan()
        self.assertEqual(plan.tension_date, AUJOURDHUI + timedelta(days=3))

        proposition = plan._proposer_reports()
        self.assertEqual(len(proposition['lignes']), 1)
        ligne = proposition['lignes'][0]
        self.assertEqual(ligne['source_ref'], 'account.move,%s' % pub.id)
        self.assertEqual(ligne['nouvelle_date'],
                         AUJOURDHUI + timedelta(days=12))
        self.assertNotIn('account.move,%s' % impot.id,
                         [l['source_ref'] for l in proposition['lignes']])
        self.assertIn("plus aucun jour negatif", proposition['explication'])

        action = self._ctx(self.env['tresorerie.report.wizard']).with_user(
            self.raf).action_assistant(plan)
        wizard = self.env['tresorerie.report.wizard'].browse(
            action['res_id'])
        self.assertEqual(wizard.origine, 'assistant')
        self.assertTrue(wizard.simule)
        self.assertFalse(wizard.apres_tension)
        self.assertEqual(wizard.apres_jours_negatifs, 0)

        # Simulation libre : un encaissement ajoute leve aussi la tension.
        resume = plan._simuler({'ajouts': [{
            'date': AUJOURDHUI, 'montant': 2000000, 'libelle': 'Pret'}]})
        self.assertFalse(resume['tension_date'])
        resume = plan._simuler({'exclure': ['account.move,%s' % pub.id]})
        self.assertFalse(resume['tension_date'])
        self.assertEqual(plan.tension_date, AUJOURDHUI + timedelta(days=3),
                         "Les simulations n'ecrivent rien")

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    def test_assistant_creux_sous_le_seuil_en_semaine(self):
        """Le solde passe sous le seuil un mercredi et remonte avant
        dimanche : c'est une tension pour le moteur, donc aussi pour
        l'assistant."""
        self.config.seuil_alerte = 500000
        self._alimenter(self.banque_compte, 1000000)
        differable = self.env['res.partner'].create(
            {'name': 'Agence pub', 'tresorerie_priorite': 'p3'})
        client = self.env['res.partner'].create({'name': 'Grossiste'})
        mercredi = AUJOURDHUI + timedelta(days=7)
        vendredi = AUJOURDHUI + timedelta(days=9)
        pub = self._facture(differable, 700000, echeance=mercredi)
        self._facture_client(client, 900000, AUJOURDHUI, vendredi)
        plan = self._plan()
        self.assertEqual(plan.tension_date, mercredi)
        self.assertFalse(plan.semaine_ids.filtered('alerte'))
        proposition = plan._proposer_reports()
        self.assertEqual([l['source_ref'] for l in proposition['lignes']],
                         ['account.move,%s' % pub.id])
        self.assertEqual(proposition['lignes'][0]['nouvelle_date'], vendredi)
        resume = plan._simuler({'dates': {
            'account.move,%s' % pub.id: vendredi}})
        self.assertFalse(resume['tension_date'])

    def test_double_validation_au_dela_du_palier(self):
        self.config.write({'palier_double_validation': 1000000})
        petite = self._saisie(self.raf, 400000, 'Petite')
        self.assertFalse(petite.double_validation)
        petite.with_user(self.directeur).action_valider()
        self.assertEqual(petite.state, 'validee')

        grosse = self._saisie(self.raf, 2500000, 'Grosse')
        self.assertTrue(grosse.double_validation)
        grosse.with_user(self.directeur).action_valider()
        self.assertEqual(grosse.state, 'soumise')
        self.assertEqual(grosse.premiere_validation_par_id, self.directeur)
        self.assertFalse(grosse.with_user(self.directeur).peut_valider)
        with self.assertRaises(UserError):
            grosse.with_user(self.directeur).action_valider()
        self.assertFalse(self._flux_de(self._plan(), grosse),
                         "Une seule validation : hors plan")
        grosse.with_user(self.directeur2).action_valider()
        self.assertEqual(grosse.state, 'validee')
        self.assertEqual(grosse.valide_par_id, self.directeur2)
        self.assertTrue(self._flux_de(self._plan(), grosse))

    def test_delegation(self):
        """Le RAF delegue valide pendant la periode, jamais ses propres
        saisies ; on ne delegue qu'a un RAF."""
        saisie_dg = self._saisie(self.directeur2, 300000)
        with self.assertRaises(UserError):
            saisie_dg.with_user(self.raf).action_valider()
        today = fields.Date.today()
        Delegation = self.env['tresorerie.delegation']
        with self.assertRaises(ValidationError):
            Delegation.with_user(self.directeur).create({
                'delegataire_id': self.lecteur.id,
                'date_debut': today, 'date_fin': today + timedelta(days=5)})
        with self.assertRaises(ValidationError):
            Delegation.with_user(self.directeur).create({
                'delegataire_id': self.directeur.id,
                'date_debut': today, 'date_fin': today + timedelta(days=5)})
        with self.assertRaises(AccessError):
            Delegation.with_user(self.raf).create({
                'delegant_id': self.directeur.id,
                'delegataire_id': self.raf.id,
                'date_debut': today, 'date_fin': today + timedelta(days=5)})
        delegation = Delegation.with_user(self.directeur).create({
            'delegataire_id': self.raf.id, 'motif': 'Conges',
            'date_debut': today - timedelta(days=1),
            'date_fin': today + timedelta(days=5)})
        self.assertTrue(delegation.en_vigueur)
        self.assertTrue(saisie_dg.with_user(self.raf).peut_valider)
        saisie_dg.with_user(self.raf).action_valider()
        self.assertEqual(saisie_dg.state, 'validee')

        propre = self._saisie(self.raf, 100000)
        with self.assertRaises(UserError):
            propre.with_user(self.raf).action_valider()

        # Delegation echue : plus de droit.
        delegation.write({'date_debut': today - timedelta(days=10),
                          'date_fin': today - timedelta(days=2)})
        autre = self._saisie(self.directeur2, 50000)
        with self.assertRaises(UserError):
            autre.with_user(self.raf).action_valider()

    # ------------------------------------------------------------------
    # Seuils, regles, horizon
    # ------------------------------------------------------------------
    def test_ecrans_de_creation_s_ouvrent(self):
        """Chaque formulaire de creation s'ouvre vide, comme dans le
        navigateur, sans qu'un calcul bute sur un champ encore vide."""
        for modele in ('tresorerie.delegation', 'tresorerie.regle.priorite',
                       'tresorerie.scenario', 'tresorerie.saisie',
                       'tresorerie.recurrent', 'tresorerie.rubrique',
                       'tresorerie.jour.special',
                       'tresorerie.coef.saisonnier', 'tresorerie.compte',
                       'tresorerie.achat.famille'):
            with self.subTest(modele=modele):
                Form(self.env[modele].with_user(self.directeur))
        Form(self.env['tresorerie.habilitation'].sudo())
        formulaire = Form(self.env['tresorerie.delegation']
                          .with_user(self.directeur))
        self.assertFalse(formulaire.en_vigueur)
        formulaire.date_fin = fields.Date.context_today(self.directeur) \
            + timedelta(days=5)
        self.assertTrue(formulaire.en_vigueur)

    def test_horizon_mois_et_seuils(self):
        self._alimenter(self.banque_compte, 1000000)
        self.config.write({
            'nb_semaines': 8, 'seuil_alerte': 100000,
            'seuil_periode_ids': [Command.create({
                'name': 'Paie et 13e mois',
                'date_debut': LUNDI + timedelta(days=7),
                'date_fin': LUNDI + timedelta(days=13),
                'montant': 5000000})]})
        self.caisse.solde_minimum = 50000
        plan = self._plan()
        self.assertEqual(plan.nb_semaines, 8)
        self.assertEqual(len(plan.semaine_ids), 8)
        self.assertEqual(plan.date_fin, LUNDI + timedelta(days=55))
        self.assertEqual(plan.mois_ids.mapped('libelle'),
                         ['Decembre 2026', 'Janvier 2027', 'Fevrier 2027'])
        self.assertEqual(plan.mois_ids[-1].solde_final, plan.solde_fin)
        semaines = plan.semaine_ids.sorted('date_debut')
        self.assertEqual(semaines[0].seuil, 100000)
        self.assertEqual(semaines[1].seuil, 5000000)
        self.assertTrue(semaines[1].alerte)
        self.assertFalse(semaines[2].alerte)
        self.assertEqual(plan.tension_date, LUNDI + timedelta(days=7))
        self.assertTrue(plan.anomalie_ids.filtered(
            lambda a: a.categorie == 'sous_seuil'
            and a.compte_id == self.caisse))
        with self.assertRaises(ValidationError):
            self.config.write({'nb_semaines': 2})

    def test_regle_de_priorite(self):
        etat = self.env['res.partner.category'].create({'name': 'Etat'})
        self.env['tresorerie.regle.priorite'].create({
            'name': 'Organismes publics', 'priorite': 'p1',
            'categorie_ids': [Command.set(etat.ids)]})
        self.env['tresorerie.regle.priorite'].create({
            'name': 'Gros montants', 'priorite': 'p3', 'sequence': 20,
            'montant_min': 5000000})
        with self.assertRaises(ValidationError):
            self.env['tresorerie.regle.priorite'].create({
                'name': 'Vide', 'priorite': 'p3'})
        cnss = self.env['res.partner'].create(
            {'name': 'CNSS', 'category_id': [Command.set(etat.ids)]})
        travaux = self.env['res.partner'].create({'name': 'BTP'})
        fiche = self.env['res.partner'].create(
            {'name': 'Banque', 'tresorerie_priorite': 'p1'})
        f1 = self._facture(cnss, 200000)
        f2 = self._facture(travaux, 6000000)
        f3 = self._facture(fiche, 7000000)
        f4 = self._facture(travaux, 100000)
        plan = self._plan()
        self.assertEqual(self._flux_de(plan, f1).priorite, 'p1')
        self.assertIn('Organismes publics', self._flux_de(plan, f1).hypothese)
        self.assertEqual(self._flux_de(plan, f2).priorite, 'p3')
        self.assertEqual(self._flux_de(plan, f3).priorite, 'p1',
                         "La fiche fournisseur passe avant les regles")
        self.assertEqual(self._flux_de(plan, f4).priorite, 'p2')

    # ------------------------------------------------------------------
    # Delais observes et controles
    # ------------------------------------------------------------------
    def test_delais_clients_observes(self):
        client = self.env['res.partner'].create({'name': 'Hotel'})
        for mois in (9, 10, 11):
            jour = AUJOURDHUI.replace(month=mois, day=1)
            facture = self._facture_client(client, 100000, jour, jour)
            self._payer(facture, jour + timedelta(days=20))
        ouverte = self._facture_client(client, 500000, AUJOURDHUI,
                                       AUJOURDHUI + timedelta(days=5))
        plan = self._plan()
        self.assertEqual(self._flux_de(plan, ouverte).date,
                         AUJOURDHUI + timedelta(days=5))
        self.config.delais_clients = True
        flux = self._flux_de(self._plan(), ouverte)
        self.assertEqual(flux.date, AUJOURDHUI + timedelta(days=25))
        self.assertEqual(flux.date_echeance, AUJOURDHUI + timedelta(days=5))
        self.assertIn('Retard moyen observe', flux.hypothese)

    def test_factures_inhabituelles(self):
        self.config.inhabituel_nouveau = 1000000
        habitue = self.env['res.partner'].create({'name': 'Gaz'})
        for i, montant in enumerate((100000, 110000, 90000, 105000, 95000)):
            jour = AVANT - timedelta(days=40 * (i + 1))
            facture = self._facture(habitue, montant, jour=jour)
            self._payer(facture, jour + timedelta(days=5))
        atypique = self._facture(habitue, 500000)
        doublon = self.env['res.partner'].create({'name': 'Transport'})
        self._facture(doublon, 400000, jour=AUJOURDHUI - timedelta(days=10))
        second = self._facture(doublon, 400000)
        nouveau = self.env['res.partner'].create({'name': 'Inconnu SARL'})
        gros = self._facture(nouveau, 1500000)
        plan = self._plan()
        inhabituels = plan.anomalie_ids.filtered(
            lambda a: a.categorie == 'inhabituel')
        par_source = {(a.source_ref._name, a.source_ref.id): a.message
                      for a in inhabituels if a.source_ref}
        self.assertIn('fois', par_source[('account.move', atypique.id)])
        self.assertIn('Doublon', par_source[('account.move', second.id)])
        self.assertIn('premiere fois', par_source[('account.move', gros.id)])
        self.assertEqual(len(inhabituels), 3)

    # ------------------------------------------------------------------
    # Note de la semaine
    # ------------------------------------------------------------------
    def test_note_de_la_semaine(self):
        plan = self._plan()
        with self.assertRaises(UserError):
            plan.with_user(self.lecteur).action_enregistrer_note('x')
        plan.with_user(self.raf).action_enregistrer_note(
            "Paie le 28 : on decale la pub.")
        self.assertEqual(plan.note_par_id, self.raf)
        self.assertEqual(plan.note_semaine_du, LUNDI)
        plan = self._plan()
        self.assertTrue(plan.note_semaine, "Recalcul : la note reste")
        action = self._ctx(plan).with_user(self.directeur).action_figer()
        fige = self.env['tresorerie.plan'].browse(action['res_id'])
        self.assertEqual(fige.note_semaine, plan.note_semaine)
        with self.assertRaises(UserError):
            fige.with_user(self.raf).action_enregistrer_note('autre')
        # La semaine suivante, la note s'efface du plan courant.
        self.env['tresorerie.plan'].with_context(
            tresorerie_aujourdhui=AUJOURDHUI + timedelta(days=7)
        )._plan_courant(self.company)
        self.assertFalse(plan.note_semaine)
        self.assertTrue(fige.note_semaine)
