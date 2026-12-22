# -*- coding: utf-8 -*-
from datetime import timedelta

import io
import zipfile

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import AUJOURDHUI, AVANT, LUNDI, TresorerieCase


@tagged('post_install', '-at_install', 'plan_tresorerie')
class TestAnalyse(TresorerieCase):
    """Alertes, synthese du lundi, ecarts prevu / reel, scenarios, exports
    et preparation des paiements."""

    def setUp(self):
        super().setUp()
        self.config.write({'seuil_alerte': 0,
                           'alertes_user_ids': [Command.set(
                               self.directeur.ids)]})

    def _messages_alerte(self, plan):
        return plan.message_ids.filtered(
            lambda m: m.message_type == 'comment'
            and self.directeur.partner_id in m.partner_ids)

    def _payer(self, facture, jour):
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=facture.ids).create({
                'payment_date': jour,
                'journal_id': self.banque_journal.id,
            })._create_payments()

    # ------------------------------------------------------------------
    def test_alertes_tension(self):
        self._alimenter(self.banque_compte, 500000)
        fournisseur = self.env['res.partner'].create({'name': 'Sucre SA'})
        self._facture(fournisseur, 800000,
                      echeance=AUJOURDHUI + timedelta(days=10))
        plan = self._plan()
        self.assertEqual(plan.tension_date, AUJOURDHUI + timedelta(days=10))
        self.assertEqual(len(self._messages_alerte(plan)), 1)
        self.assertEqual(plan.alerte_tension_du, plan.tension_date)
        activite = plan.activity_ids.filtered(
            lambda a: a.user_id == self.directeur)
        self.assertEqual(len(activite), 1)
        # Meme tension : pas de nouveau message ni de nouvelle activite.
        plan = self._plan()
        self.assertEqual(len(self._messages_alerte(plan)), 1)
        self.assertEqual(len(plan.activity_ids), 1)
        # Tension plus proche : nouveau message, activite non doublee.
        self._facture(fournisseur, 600000,
                      echeance=AUJOURDHUI + timedelta(days=2))
        plan = self._plan()
        self.assertEqual(plan.tension_date, AUJOURDHUI + timedelta(days=2))
        self.assertEqual(len(self._messages_alerte(plan)), 2)
        self.assertEqual(len(plan.activity_ids), 1)
        # Alertes coupees : le suivi continue, sans message.
        self.config.alertes_actives = False
        self._facture(fournisseur, 100000, echeance=AUJOURDHUI)
        plan = self._plan()
        self.assertEqual(len(self._messages_alerte(plan)), 2)

    def test_synthese_et_tache_du_lundi(self):
        """Version du lundi precedent, facture payee dans la semaine : le
        lundi suivant, la version figee porte la synthese et la semaine
        ecoulee est analysee."""
        self._alimenter(self.banque_compte, 1000000)
        fournisseur = self.env['res.partner'].create({'name': 'Lait SA'})
        facture = self._facture(fournisseur, 300000, jour=AVANT,
                                echeance=LUNDI - timedelta(days=5))
        Plan = self.env['tresorerie.plan']
        lundi_avant = LUNDI - timedelta(days=7)
        Plan.with_context(tresorerie_aujourdhui=lundi_avant)._cron_figer_lundi()
        fige_avant = Plan.search([('state', '=', 'fige'),
                                  ('date_debut', '=', lundi_avant)])
        self.assertEqual(len(fige_avant), 1)
        self.assertTrue(fige_avant.synthese)
        self.assertEqual(fige_avant.synthese_source, 'regles')
        self._payer(facture, LUNDI - timedelta(days=4))

        Plan.with_context(tresorerie_aujourdhui=LUNDI)._cron_figer_lundi()
        ecart = self.env['tresorerie.ecart'].search(
            [('date_debut', '=', lundi_avant)])
        self.assertEqual(len(ecart), 1)
        self.assertEqual(ecart.plan_fige_id, fige_avant)
        self.assertEqual(ecart.total_prevu, -300000)
        self.assertEqual(ecart.total_reel, -300000)
        self.assertEqual(ecart.solde_prevu, 700000)
        self.assertEqual(ecart.solde_reel, 700000)
        # Deuxieme passage : rien de plus.
        Plan.with_context(tresorerie_aujourdhui=LUNDI)._cron_figer_lundi()
        self.assertEqual(self.env['tresorerie.ecart'].search_count([]), 1)
        courant = Plan.search([('state', '=', 'courant')])
        self.assertIn("Tresorerie de l'instant", courant.synthese)
        self.assertTrue(courant.message_ids.filtered(
            lambda m: 'synthese' in (m.subject or '')))
        # Commentaire du RAF conserve au recalcul.
        ligne = ecart.ligne_ids[:1]
        rubrique = ligne.rubrique_id
        ligne.with_user(self.raf).write({'commentaire': 'Paye a temps'})
        ecart.with_user(self.raf).with_context(
            tresorerie_aujourdhui=LUNDI).action_recalculer()
        self.assertEqual(ecart.ligne_ids.filtered(
            lambda l: l.rubrique_id == rubrique).commentaire,
            'Paye a temps')
        with self.assertRaises(UserError):
            self.env['tresorerie.ecart'].with_user(self.lecteur) \
                .action_nouvelle_analyse(fige_avant.id)

    def test_scenarios(self):
        self._alimenter(self.banque_compte, 1000000)
        fournisseur = self.env['res.partner'].create({'name': 'Huile SA'})
        facture = self._facture(fournisseur, 600000,
                                echeance=AUJOURDHUI + timedelta(days=2))
        plan = self._plan()
        rubrique = self._flux_de(plan, facture).rubrique_id
        Scenario = self.env['tresorerie.scenario'].with_context(
            tresorerie_aujourdhui=AUJOURDHUI)
        depense = Scenario.create({
            'name': 'Reparation camion',
            'ligne_ids': [Command.create({
                'type': 'ajout', 'date': AUJOURDHUI + timedelta(days=5),
                'sens': 'sortie', 'montant': 500000})]})
        decale = Scenario.create({
            'name': 'Fournisseurs payes 30 jours plus tard',
            'ligne_ids': [Command.create({
                'type': 'decalage', 'rubrique_id': rubrique.id,
                'jours': 30})]})
        retire = Scenario.create({
            'name': 'Sans fournisseurs',
            'ligne_ids': [Command.create({
                'type': 'exclusion', 'rubrique_id': rubrique.id})]})
        (depense | decale | retire).with_user(self.raf).action_calculer()
        self.assertEqual(depense.tension_date,
                         AUJOURDHUI + timedelta(days=5))
        self.assertEqual(depense.ecart_solde_fin, -500000)
        self.assertFalse(decale.tension_date)
        self.assertEqual(decale.ecart_solde_fin, 0)
        self.assertEqual(decale.point_bas, 1000000 - 600000)
        self.assertEqual(retire.ecart_solde_fin, 600000)
        self.assertIn('Scenario', retire.resultat)
        self.assertFalse(plan.tension_date, "Le plan n'a pas bouge")
        with self.assertRaises(UserError):
            depense.with_user(self.lecteur).action_calculer()

    def test_exports(self):
        self._alimenter(self.banque_compte, 1000000)
        fournisseur = self.env['res.partner'].create({'name': 'Gaz SA'})
        self._facture(fournisseur, 200000)
        plan = self._plan()
        plan.with_user(self.raf).action_enregistrer_note("RAS")
        contenu = plan.with_user(self.lecteur)._export_xlsx()
        self.assertTrue(contenu.startswith(b'PK'))
        self.assertTrue(plan._nom_export().endswith('.xlsx'))
        action = plan.with_user(self.lecteur).action_exporter_xlsx()
        self.assertEqual(action['url'], '/plan_tresorerie/export/%s'
                         % plan.id)
        html, __ = self.env['ir.actions.report']._render_qweb_html(
            'plan_tresorerie.action_report_tresorerie_plan', plan.ids)
        self.assertIn(b'Plan de tresorerie', html)
        self.assertIn(b'RAS', html)

    def test_gel_du_lundi_survit_a_une_erreur(self):
        """Une synthese ou une analyse en echec ne defait pas le gel."""
        self._alimenter(self.banque_compte, 1000000)
        Plan = self.env['tresorerie.plan']

        def panne(plan, fige):
            raise RuntimeError("panne simulee")

        self.patch(type(Plan), '_apres_gel_lundi', panne)
        with mute_logger('odoo.addons.plan_tresorerie.models.tresorerie_plan'):
            Plan.with_context(tresorerie_aujourdhui=LUNDI)._cron_figer_lundi()
        self.assertEqual(Plan.search_count([
            ('state', '=', 'fige'), ('type_gel', '=', 'lundi')]), 1)

    def test_export_piece_supprimee_et_formule(self):
        """Une piece supprimee ne fait pas echouer l'export, et un libelle
        « =... » reste du texte."""
        self._alimenter(self.banque_compte, 1000000)
        fournisseur = self.env['res.partner'].create({'name': 'Gaz SA'})
        self._facture(fournisseur, 200000)
        plan = self._plan()
        flux = plan.flux_ids.filtered(lambda f: f.sens == 'sortie')[:1]
        flux.write({'libelle': '=HYPERLINK("http://exemple.test","x")',
                    'source_ref': 'account.move,%s' % 99999999})
        contenu = plan.with_user(self.lecteur)._export_xlsx()
        with zipfile.ZipFile(io.BytesIO(contenu)) as classeur:
            feuilles = "".join(
                classeur.read(nom).decode() for nom in classeur.namelist()
                if nom.startswith('xl/worksheets/'))
            textes = classeur.read('xl/sharedStrings.xml').decode()
        self.assertNotIn('HYPERLINK', feuilles)
        self.assertIn('=HYPERLINK(', textes)
        self.assertFalse(flux.source_ref)

    def test_version_figee_et_ecarts_proteges(self):
        plan = self._plan()
        fige = plan._copier_fige('manuel', "Gel de test")
        with self.assertRaises(UserError):
            fige.with_user(self.raf).action_envoyer_synthese()
        self.assertFalse(fige.synthese)
        rubrique = self.env['tresorerie.rubrique'].search([], limit=1)
        ecart = self.env['tresorerie.ecart'].sudo().create({
            'company_id': plan.company_id.id, 'plan_fige_id': fige.id,
            'date_debut': fige.date_debut,
            'date_fin': fige.date_debut + timedelta(days=6),
            'ligne_ids': [Command.create({'rubrique_id': rubrique.id,
                                          'prevu': -100, 'reel': -50})]})
        ligne = ecart.ligne_ids
        ligne.with_user(self.raf).write({'commentaire': "Report fournisseur"})
        ecart.with_user(self.raf).write({'ligne_ids': [Command.update(
            ligne.id, {'commentaire': "Accord du fournisseur"})]})
        self.assertEqual(ligne.commentaire, "Accord du fournisseur")
        with self.assertRaises(AccessError):
            ligne.with_user(self.raf).write({'prevu': -50})
        with self.assertRaises(AccessError):
            ecart.with_user(self.raf).write({'solde_reel': 1})
        self.assertEqual(ligne.prevu, -100)

    def test_preparer_paiements(self):
        fournisseur = self.env['res.partner'].create({'name': 'Papier SA'})
        facture = self._facture(fournisseur, 250000)
        litige = self._facture(fournisseur, 100000)
        plan = self._plan()
        flux = self._flux_de(plan, facture)
        action = flux.with_user(self.raf).action_preparer_paiements()
        self.assertEqual(action['res_model'], 'account.payment.register')
        assistant = self.env['account.payment.register'].with_context(
            action['context']).create({})
        self.assertEqual(assistant.amount, 250000)
        with self.assertRaises(UserError):
            flux.with_user(self.lecteur).action_preparer_paiements()
        litige.write({'tresorerie_litige': True,
                      'tresorerie_litige_motif': 'Quantites'})
        self.assertFalse(self._flux_de(self._plan(), litige))

    def test_actions_ouvertes_par_le_tableau_de_bord(self):
        """Le tableau de bord ouvre ces actions sans passer par un bouton de
        vue : Odoo ne complete pas « views », et sans elles l'ecran plante."""
        self._alimenter(self.banque_compte, 100000)
        fournisseur = self.env['res.partner'].create({'name': 'Verrerie'})
        facture = self._facture(fournisseur, 200000)
        plan = self._plan()
        anomalie = self.env['tresorerie.anomalie'].sudo().create({
            'plan_id': plan.id, 'categorie': 'configuration',
            'message': 'Essai', 'source_ref': 'res.partner,%s'
            % fournisseur.id})
        for action in (plan.action_voir_anomalies(),
                       self._flux_de(plan, facture).action_ouvrir_source(),
                       anomalie.action_ouvrir_source()):
            with self.subTest(modele=action['res_model']):
                self.assertEqual([type_vue for __, type_vue
                                  in action['views']],
                                 action['view_mode'].split(','))
        # Sans mise en page de document, le PDF passe d'abord par
        # l'assistant standard, une fenetre elle aussi.
        for action in (plan.action_exporter_xlsx(), plan.action_imprimer()):
            if action['type'] == 'ir.actions.act_window':
                self.assertTrue(action['views'])
            else:
                self.assertIn(action['type'], ('ir.actions.act_url',
                                               'ir.actions.report'))

    def test_tableau_bord_banques_mois_note(self):
        self.config.seuil_alerte = 0
        self._alimenter(self.banque_compte, 1000000)
        self._alimenter(self.caisse_compte, 300000)
        fournisseur = self.env['res.partner'].create({'name': 'Imprimerie'})
        self._facture(fournisseur, 200000,
                      echeance=AUJOURDHUI + timedelta(days=3))
        plan = self._plan()
        plan.with_user(self.raf).action_enregistrer_note("Relance client X.")
        Plan = self.env['tresorerie.plan'].with_context(
            tresorerie_aujourdhui=AUJOURDHUI)
        donnees = Plan.with_user(self.lecteur).get_tableau_bord()
        # Banques seules : la caisse est ecartee, la facture (sans compte
        # designe) est supposee payee par la banque.
        banques = donnees['banques']
        self.assertEqual(banques['tresorerie'], 1000000)
        self.assertEqual(banques['semaines'][0]['solde_final'], 800000)
        self.assertEqual(donnees['semaines'][0]['solde_final'], 1100000)
        self.assertEqual(len(banques['semaines']), donnees['nb_semaines'])
        # Mois de l'horizon (13 semaines a partir du 14/12 : dec. a mars).
        self.assertEqual([m['libelle'] for m in donnees['mois']][:2],
                         ['Decembre 2026', 'Janvier 2027'])
        self.assertEqual(donnees['mois'][-1]['solde_final'],
                         donnees['semaines'][-1]['solde_final'])
        self.assertEqual(len(banques['mois']), len(donnees['mois']))
        # Note : lue par tous, modifiable par le RAF seul.
        self.assertEqual(donnees['note']['texte'], "Relance client X.")
        self.assertFalse(donnees['note']['peut_modifier'])
        self.assertTrue(Plan.with_user(self.raf).get_tableau_bord()[
            'note']['peut_modifier'])
        self.assertFalse(donnees['synthese']['ia_active'])
        self.assertEqual(donnees['reports'], {'nombre': 0, 'montant': 0.0})
        self.assertEqual(donnees['groupe'], [])
        # Impression PDF depuis le tableau de bord.
        action = plan.with_user(self.lecteur).action_imprimer()
        self.assertEqual(action['report_name'],
                         'plan_tresorerie.report_tresorerie_plan')
