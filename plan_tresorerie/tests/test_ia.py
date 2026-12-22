# -*- coding: utf-8 -*-
"""Assistant IA : le service est simule, aucun appel ne sort du poste."""
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from odoo.tests import tagged

from odoo.addons.plan_tresorerie.models import tresorerie_ia

from .common import AUJOURDHUI, TresorerieCase


class _ServiceSimule:
    """Remplace le module ``anthropic`` : renvoie les reponses prevues et
    garde les requetes pour verification."""

    class _Erreur(Exception):
        status_code = 500

    AuthenticationError = type('AuthenticationError', (_Erreur,), {})
    RateLimitError = type('RateLimitError', (_Erreur,), {})
    APIStatusError = type('APIStatusError', (_Erreur,), {})
    APIConnectionError = type('APIConnectionError', (_Erreur,), {})
    APIError = _Erreur

    def __init__(self, *reponses):
        self.reponses = list(reponses)
        self.appels = []

    def Anthropic(self, **options):
        return self

    @property
    def beta(self):
        return self

    @property
    def messages(self):
        return self

    def create(self, **requete):
        self.appels.append(requete)
        reponse = self.reponses.pop(0)
        if isinstance(reponse, Exception):
            raise reponse
        return SimpleNamespace(stop_reason='end_turn', content=[
            SimpleNamespace(type='text', text=json.dumps(reponse))])


@tagged('post_install', '-at_install', 'plan_tresorerie')
class TestAssistantIA(TresorerieCase):

    def setUp(self):
        super().setUp()
        self.config.write({'seuil_alerte': 0, 'ia_active': True,
                           'alertes_actives': False})
        self.env['ir.config_parameter'].sudo().set_param(
            'plan_tresorerie.cle_api', 'cle-de-test')

    def _simuler(self, *reponses):
        service = _ServiceSimule(*reponses)
        return service, patch.object(tresorerie_ia, 'anthropic', service)

    def test_synthese_anonymisee(self):
        self._alimenter(self.banque_compte, 1000000)
        fournisseur = self.env['res.partner'].create(
            {'name': 'Brasserie Kpedji'})
        self._facture(fournisseur, 1500000,
                      echeance=AUJOURDHUI + timedelta(days=3))
        plan = self._plan()
        alias = self.env['tresorerie.ia']._pseudonymes(
            self.company, plan=plan).vers_pseudo['Brasserie Kpedji']
        service, simulation = self._simuler({
            'situation': "Tension le 19/12 a cause de %s." % alias,
            'points_cles': ["Tresorerie de 1 000 000."],
            'vigilance': ["Paiement de %s a negocier." % alias],
            'decisions': [],
        })
        with simulation:
            plan.with_user(self.raf).action_rediger_synthese()
        self.assertEqual(plan.synthese_source, 'ia')
        self.assertIn('Brasserie Kpedji', plan.synthese)
        self.assertNotIn(alias, plan.synthese)
        envoye = service.appels[0]['messages'][0]['content']
        self.assertNotIn('Brasserie Kpedji', envoye)
        self.assertNotIn(self.company.name, envoye)
        self.assertEqual(service.appels[0]['model'], 'claude-opus-5-5')
        self.assertEqual(service.appels[0]['extra_body'],
                         {'fallbacks': 'default'})
        self.assertEqual(service.appels[0]['output_config']['format']['type'],
                         'json_schema')

    def test_pseudonymes_noms_particuliers(self):
        pseudo = tresorerie_ia._Pseudonymes(True)
        pseudo.ajouter('ETS A\\1 B', 'Tiers')
        pseudo.ajouter('Ali', 'Tiers')
        texte = pseudo.masquer("Payer ETS A\\1 B et Ali ; Alimentation")
        self.assertEqual(texte, "Payer Tiers 1 et Tiers 2 ; Alimentation")
        self.assertEqual(pseudo.retablir(texte),
                         "Payer ETS A\\1 B et Ali ; Alimentation")

    def test_repli_sans_ia(self):
        plan = self._plan()
        service, simulation = self._simuler(
            _ServiceSimule.APIConnectionError("hors ligne"))
        with simulation:
            plan.with_user(self.raf).action_rediger_synthese()
        self.assertEqual(plan.synthese_source, 'regles')
        self.assertIn("Tresorerie de l'instant", plan.synthese)
        self.assertTrue(plan.message_ids.filtered(
            lambda m: 'Assistant IA indisponible' in (m.body or '')))
        # Assistant desactive : aucun appel.
        self.config.ia_active = False
        service, simulation = self._simuler()
        with simulation:
            plan.with_user(self.raf).action_rediger_synthese()
        self.assertFalse(service.appels)
        self.assertEqual(plan.synthese_source, 'regles')

    def test_avis_sur_arbitrage(self):
        self._alimenter(self.banque_compte, 1000000)
        pub = self.env['res.partner'].create(
            {'name': 'Agence Lumiere', 'tresorerie_priorite': 'p3'})
        client = self.env['res.partner'].create({'name': 'Grossiste'})
        self._facture(pub, 1200000, echeance=AUJOURDHUI + timedelta(days=2))
        facture = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': client.id,
            'invoice_date': AUJOURDHUI, 'date': AUJOURDHUI,
            'invoice_date_due': AUJOURDHUI + timedelta(days=10),
            'invoice_line_ids': [(0, 0, {
                'name': 'vente', 'quantity': 1, 'price_unit': 900000,
                'tax_ids': [(5, 0, 0)]})],
        })
        facture.action_post()
        plan = self._plan()
        self.assertTrue(plan.tension_date)
        alias = self.env['tresorerie.ia']._pseudonymes(
            self.company, plan=plan, partenaires=pub).vers_pseudo[
                'Agence Lumiere']
        service, simulation = self._simuler({
            'explication': "Decaler %s apres l'encaissement client." % alias,
            'risques': ["%s peut suspendre ses prestations." % alias],
        })
        with simulation:
            action = self.env['tresorerie.report.wizard'].with_user(
                self.raf).with_context(tresorerie_aujourdhui=AUJOURDHUI) \
                .action_assistant(plan)
        wizard = self.env['tresorerie.report.wizard'].browse(
            action['res_id'])
        self.assertIn("Avis de l'assistant IA", wizard.explication)
        self.assertIn('Agence Lumiere', wizard.explication)
        self.assertNotIn('Agence Lumiere',
                         service.appels[0]['messages'][0]['content'])

    def test_classement_des_mouvements(self):
        divers = self.env['account.account'].create({
            'code': '999100', 'name': 'Frais de gardiennage',
            'account_type': 'expense'})
        self._alimenter(self.banque_compte, 1000000)
        self._ecriture([(self.banque_compte, -80000, None),
                        (divers, 80000, None)], jour=AUJOURDHUI)
        plan = self._plan()
        autres = self.env['tresorerie.rubrique']._par_code(
            'DEC-AUT', self.company)
        fixes = self.env['tresorerie.rubrique']._par_code(
            'DEC-FIX', self.company)
        self.assertTrue(plan.flux_ids.filtered(
            lambda f: f.rubrique_id == autres and f.montant == -80000))
        action = self.env['tresorerie.classement.wizard'].with_user(
            self.raf).action_ouvrir(plan)
        wizard = self.env['tresorerie.classement.wizard'].browse(
            action['res_id'])
        ligne = wizard.ligne_ids.filtered(lambda l: l.account_id == divers)
        self.assertEqual(ligne.montant, 80000)
        service, simulation = self._simuler({'propositions': [{
            'compte': '999100', 'rubrique': fixes.code,
            'raison': "Charge fixe de securite."}]})
        with simulation:
            wizard.action_proposer_ia()
        self.assertEqual(ligne.rubrique_id, fixes)
        self.assertTrue(ligne.proposee_par_ia)
        self.assertIn('999100', service.appels[0]['messages'][0]['content'])
        self.assertFalse(wizard.with_user(self.raf).peut_appliquer)
        wizard.with_user(self.directeur).with_context(
            tresorerie_aujourdhui=AUJOURDHUI).action_appliquer()
        self.assertIn('999100', fixes.prefixes)
        self.assertTrue(plan.flux_ids.filtered(
            lambda f: f.rubrique_id == fixes and f.montant == -80000))
