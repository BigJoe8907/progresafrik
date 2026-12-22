# -*- coding: utf-8 -*-
import base64
import io
import zipfile
from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.plan_tresorerie.models.tresorerie_config import (
    GROUPE_DIRECTION, GROUPE_RAF, a_le_role, est_valideur, niveau, valideurs)
from odoo.addons.plan_tresorerie.models.tresorerie_ecart import (
    fin_de_mois, premier_lundi)

from .common import AUJOURDHUI, AVANT, LUNDI, TresorerieCase


@tagged('post_install', '-at_install', 'plan_tresorerie')
class TestComplements(TresorerieCase):
    """Paiements imprevus, comparaison du mois, achats courants, export des
    scenarios et roles par societe."""

    def setUp(self):
        super().setUp()
        self.config.write({'seuil_alerte': 0, 'imprevu_montant': 100000,
                           'alertes_user_ids': [Command.set(
                               self.directeur.ids)]})

    def _partenaire(self, nom):
        return self.env['res.partner'].create({'name': nom})

    def _payer(self, partner, montant, jour, compte=None):
        """Reglement direct depuis la banque."""
        compte = compte or self.company_data['default_account_payable']
        return self._ecriture([(compte, montant, partner),
                               (self.banque_compte, -montant, partner)], jour)

    def _geler(self, lundi):
        Plan = self.env['tresorerie.plan']
        Plan.with_context(tresorerie_aujourdhui=lundi)._cron_figer_lundi()
        return Plan.search([('state', '=', 'fige'),
                            ('date_debut', '=', lundi)])

    def _imprevus(self, plan):
        return plan.anomalie_ids.filtered(lambda a: a.categorie == 'imprevu')

    # ------------------------------------------------------------------
    # Paiements imprevus ou superieurs a la prevision
    # ------------------------------------------------------------------
    def test_alerte_paiement_imprevu(self):
        self._alimenter(self.banque_compte, 5000000)
        prevu = self._partenaire('Minoterie')
        self._facture(prevu, 300000, jour=AVANT, echeance=AUJOURDHUI)
        self.assertEqual(len(self._geler(LUNDI)), 1)
        self.assertFalse(self._imprevus(self._plan()))

        # Paye comme prevu, petite depense, virement de fonds : rien.
        self._payer(prevu, 300000, AUJOURDHUI)
        self._payer(self._partenaire('Quincaillerie'), 40000, AUJOURDHUI)
        interne = self.env['account.account'].create({
            'code': '588000', 'name': 'Virements internes test',
            'account_type': 'asset_current', 'reconcile': True})
        self._ecriture([(interne, 700000, None),
                        (self.banque_compte, -700000, None)], AUJOURDHUI)
        self.assertFalse(self._imprevus(self._plan()))

        # Un paiement absent de la version du lundi : alerte immediate.
        inconnu = self._partenaire('Garage')
        piece = self._payer(inconnu, 250000, AUJOURDHUI)
        plan = self._plan()
        alerte = self._imprevus(plan)
        self.assertEqual(len(alerte), 1)
        self.assertEqual(alerte.montant, 250000)
        self.assertEqual(alerte.source_ref, piece)
        self.assertIn('Garage', alerte.message)
        activites = plan.activity_ids.filtered(
            lambda a: a.user_id == self.directeur
            and 'imprevu' in (a.summary or ''))
        self.assertEqual(len(activites), 1)
        messages = plan.message_ids.filtered(
            lambda m: 'Garage' in (m.body or '')
            and self.directeur.partner_id in m.partner_ids)
        self.assertEqual(len(messages), 1)
        # Recalcul : l'alerte reste au plan, sans nouveau message.
        plan = self._plan()
        self.assertEqual(len(self._imprevus(plan)), 1)
        self.assertEqual(len(plan.message_ids.filtered(
            lambda m: 'Garage' in (m.body or '')
            and self.directeur.partner_id in m.partner_ids)), 1)

    def test_alerte_depassement(self):
        self._alimenter(self.banque_compte, 5000000)
        partner = self._partenaire('Laiterie')
        self._facture(partner, 300000, jour=AVANT, echeance=AUJOURDHUI)
        self._geler(LUNDI)
        self._payer(partner, 325000, LUNDI)   # +8 % : tolere
        self.assertFalse(self._imprevus(self._plan()))
        self._payer(partner, 60000, AUJOURDHUI)  # +28 % en tout
        alerte = self._imprevus(self._plan())
        self.assertEqual(len(alerte), 1)
        self.assertEqual(alerte.montant, 385000)
        self.assertIn('+28', alerte.message)

    def test_paie_prevue_sans_tiers(self):
        """La paie est prevue en un montant et payee salarie par salarie :
        aucune alerte tant que le total prevu n'est pas depasse. Une saisie
        exceptionnelle sans tiers reconnait son paiement au montant."""
        self._alimenter(self.banque_compte, 9000000)
        dette = self.env['account.account'].create({
            'code': '422900', 'name': 'Personnel, remunerations dues test',
            'account_type': 'liability_current', 'reconcile': True})
        self.env['tresorerie.recurrent'].create({
            'name': 'Paie', 'remplacement': 'ecriture', 'montant': 900000,
            'compte_dette_ids': [Command.set(dette.ids)],
            'rubrique_id': self.env.ref(
                'plan_tresorerie.rubrique_salaires').id,
            'jour_echeance': 17, 'date_debut': date(2026, 12, 1)})
        devis = self.env['ir.attachment'].with_user(self.raf).create({
            'name': 'devis.pdf', 'datas': base64.b64encode(b'%PDF-1.4')})
        saisie = self.env['tresorerie.saisie'].with_user(self.raf).create({
            'name': 'Four', 'sens': 'sortie', 'montant': 450000,
            'priorite': 'p2',
            'justificatif_ids': [Command.set(devis.ids)],
            'date': AUJOURDHUI, 'rubrique_id': self.env.ref(
                'plan_tresorerie.rubrique_investissements').id})
        saisie.with_user(self.raf).action_soumettre()
        saisie.with_user(self.directeur).action_valider()
        self._geler(LUNDI)
        for rang in range(3):
            self._payer(self._partenaire('Salarie %s' % rang), 300000,
                        AUJOURDHUI, compte=dette)
        self._payer(self._partenaire('Equipements'), 450000, AUJOURDHUI)
        self.assertFalse(self._imprevus(self._plan()))

    def _paie(self, montant=900000):
        dette = self.env['account.account'].create({
            'code': '422901', 'name': 'Personnel, remunerations dues test',
            'account_type': 'liability_current', 'reconcile': True})
        self.env['tresorerie.recurrent'].create({
            'name': 'Paie', 'remplacement': 'ecriture', 'montant': montant,
            'compte_dette_ids': [Command.set(dette.ids)],
            'rubrique_id': self.env.ref(
                'plan_tresorerie.rubrique_salaires').id,
            'jour_echeance': 17, 'date_debut': date(2026, 12, 1)})
        return dette

    def test_imprevu_proche_d_une_prevision_sans_tiers(self):
        """Un imprevu d'un montant voisin de la paie reste un imprevu, et
        ne prend pas la place de la paie."""
        self._alimenter(self.banque_compte, 9000000)
        dette = self._paie()
        self._geler(LUNDI)
        self._payer(self._partenaire('Garage'), 850000, AUJOURDHUI)
        self._payer(self._partenaire('Salarie'), 900000, AUJOURDHUI,
                    compte=dette)
        alerte = self._imprevus(self._plan())
        self.assertEqual(alerte.mapped('montant'), [850000])

    def test_paiement_anticipe_et_piece_reglee(self):
        self._alimenter(self.banque_compte, 9000000)
        partner = self._partenaire('Laiterie')
        self._facture(partner, 100000, jour=AVANT, echeance=AUJOURDHUI)
        plus_tard = self._facture(partner, 500000, jour=AVANT,
                                  echeance=AUJOURDHUI + timedelta(days=21))
        self._geler(LUNDI)
        # Reglee trois semaines plus tot : prevue, seulement avancee.
        self._payer(partner, 100000, AUJOURDHUI)
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=plus_tard.ids).create({
                'payment_date': AUJOURDHUI,
                'journal_id': self.banque_journal.id})._create_payments()
        self.assertFalse(self._imprevus(self._plan()))
        # Un troisieme paiement, lui, ne correspond a rien.
        self._payer(partner, 200000, AUJOURDHUI)
        alerte = self._imprevus(self._plan())
        self.assertEqual(alerte.montant, 800000)

    def test_recurrent_paye_sans_tiers_et_releve_a_identifier(self):
        self._alimenter(self.banque_compte, 9000000)
        social = self.env['account.account'].create({
            'code': '431900', 'name': 'Securite sociale test',
            'account_type': 'liability_current', 'reconcile': True})
        self.env['tresorerie.recurrent'].create({
            'name': 'CNSS', 'montant': 400000, 'jour_echeance': 17,
            'partner_id': self._partenaire('CNSS').id,
            'date_debut': date(2026, 12, 1), 'rubrique_id': self.env.ref(
                'plan_tresorerie.rubrique_social').id})
        self._geler(LUNDI)
        self._ecriture([(social, 400000, None),
                        (self.banque_compte, -400000, None)], AUJOURDHUI)
        # Debit de releve pas encore rapproche : a identifier, pas imprevu.
        self.env['account.bank.statement.line'].create({
            'journal_id': self.banque_journal.id, 'date': AUJOURDHUI,
            'payment_ref': 'CHQ 1204', 'amount': -300000})
        self.assertFalse(self._imprevus(self._plan()))

    # ------------------------------------------------------------------
    # Analyse : depenses sans prevision et mois
    # ------------------------------------------------------------------
    def test_periode_du_mois(self):
        self.assertEqual(premier_lundi(date(2026, 11, 20)), date(2026, 11, 2))
        self.assertEqual(premier_lundi(date(2026, 6, 1)), date(2026, 6, 1))
        self.assertEqual(fin_de_mois(date(2026, 11, 2)), date(2026, 12, 6))

    def test_analyse_du_mois(self):
        debut = date(2026, 11, 2)
        self._alimenter(self.banque_compte, 5000000, jour=date(2026, 10, 1))
        prevu = self._partenaire('Emballages')
        self._facture(prevu, 400000, jour=date(2026, 10, 15),
                      echeance=date(2026, 11, 20))
        version = self._geler(debut)
        self.assertTrue(version.est_premier_lundi)
        self._payer(prevu, 400000, date(2026, 11, 20))
        inconnu = self._partenaire('Plombier')
        self._payer(inconnu, 150000, date(2026, 11, 10))
        self._payer(inconnu, 200000, date(2026, 12, 5))
        self._payer(inconnu, 999000, date(2026, 12, 7))  # mois suivant
        Ecart = self.env['tresorerie.ecart']

        self._geler(date(2026, 12, 7))
        mois = Ecart.search([('type_periode', '=', 'mois')])
        self.assertEqual(len(mois), 1)
        self.assertEqual(mois.plan_fige_id, version)
        self.assertEqual((mois.date_debut, mois.date_fin),
                         (debut, date(2026, 12, 6)))
        self.assertIn('novembre 2026', mois.name)
        self.assertEqual(mois.total_prevu, -400000)
        self.assertEqual(mois.total_reel, -750000)
        self.assertEqual(mois.solde_reel, 5000000 - 750000)
        self.assertEqual(mois.solde_prevu, 5000000 - 400000)
        # Les depenses sans prevision, une par une.
        self.assertEqual(sorted(mois.imprevu_ids.mapped('montant')),
                         [150000, 200000])
        self.assertEqual(mois.nb_imprevus, 2)
        self.assertEqual(mois.montant_imprevus, 350000)
        self.assertEqual(mois.imprevu_ids.partner_id, inconnu)
        # Le lundi suivant n'est pas le premier du mois : rien de plus.
        self._geler(LUNDI)
        self.assertEqual(
            Ecart.search_count([('type_periode', '=', 'mois')]), 1)

        # Le RAF explique ; il ne touche pas aux montants.
        ligne = mois.imprevu_ids[0]
        libelle = ligne.libelle
        ligne.with_user(self.raf).write({'commentaire': 'Fuite urgente'})
        with self.assertRaises(AccessError), mute_logger('odoo.models'):
            ligne.with_user(self.raf).write({'montant': 1})
        with self.assertRaises(AccessError), mute_logger('odoo.models'):
            ligne.with_user(self.lecteur).write({'commentaire': 'x'})
        mois.with_user(self.raf).action_recalculer()
        self.assertEqual(mois.imprevu_ids.filtered(
            lambda i: i.libelle == libelle).commentaire, 'Fuite urgente')
        # Meme analyse a la demande ; la semaine reste une analyse a part.
        action = version.with_user(self.raf).action_analyser_mois()
        self.assertEqual(action['res_id'], mois.id)
        action = version.with_user(self.raf).action_analyser_ecarts()
        semaine = Ecart.browse(action['res_id'])
        self.assertNotEqual(semaine, mois)
        self.assertEqual(semaine.type_periode, 'semaine')
        self.assertFalse(semaine.imprevu_ids)
        with self.assertRaises(UserError):
            self._geler(LUNDI).with_user(self.raf).action_analyser_mois()

    # ------------------------------------------------------------------
    # Achats courants par famille
    # ------------------------------------------------------------------
    def _famille(self, **valeurs):
        return self.env['tresorerie.achat.famille'].create(dict({
            'name': 'Farine', 'compte_charge_ids': [Command.set(
                self.company_data['default_account_expense'].ids)],
        }, **valeurs))

    def _besoins(self, famille):
        flux = self._flux_de(self._plan(), famille).sorted('date')
        return [(f.date, -f.montant) for f in flux]

    def test_achats_courants_par_semaine(self):
        self._alimenter(self.banque_compte, 9000000)
        partner = self._partenaire('Moulins')
        for rang, montant in enumerate((100000, 200000, 300000, 900000), 1):
            self._facture(partner, montant,
                          jour=LUNDI - timedelta(days=7 * rang))
        famille = self._famille()
        # 4 semaines connues, plus faible et plus forte retirees.
        self.assertEqual(famille.with_context(
            tresorerie_aujourdhui=AUJOURDHUI).besoin, 250000)
        besoins = self._besoins(famille)
        self.assertEqual(len(besoins), 13)
        self.assertEqual(besoins[0], (AUJOURDHUI, 250000))
        self.assertEqual(besoins[1], (LUNDI + timedelta(days=7), 250000))

        # Une facture de la semaine couvre une partie du besoin.
        self._facture(partner, 100000, jour=AUJOURDHUI)
        self.assertEqual(self._besoins(famille)[0], (AUJOURDHUI, 150000))
        # Au-dela du besoin : plus rien a prevoir, jamais de negatif, et la
        # semaine suivante garde son besoin entier.
        self._facture(partner, 400000, jour=AUJOURDHUI)
        besoins = self._besoins(famille)
        self.assertEqual(len(besoins), 12)
        self.assertEqual(besoins[0], (LUNDI + timedelta(days=7), 250000))

        # Le delai deplace le paiement, pas la periode du besoin.
        famille.delai_paiement = 30
        flux = self._flux_de(self._plan(), famille).sorted('date')[0]
        self.assertEqual(flux.date, LUNDI + timedelta(days=37))
        self.assertIn('besoin du 21/12/2026', flux.libelle)

    def test_achats_courants_commande_et_mois(self):
        self._alimenter(self.banque_compte, 9000000)
        partner = self._partenaire('Beurrerie')
        categorie = self.env['product.category'].create({'name': 'Beurre'})
        produit = self.env['product.product'].create({
            'name': 'Beurre doux', 'type': 'consu',
            'categ_id': categorie.id, 'standard_price': 1000,
            'supplier_taxes_id': [Command.clear()]})
        famille = self._famille(
            name='Beurre', compte_charge_ids=False,
            categ_ids=[Command.set(categorie.ids)], periode='mois',
            methode='manuel', montant=500000)
        besoins = self._besoins(famille)
        self.assertEqual(besoins, [
            (AUJOURDHUI, 500000), (date(2027, 1, 1), 500000),
            (date(2027, 2, 1), 500000), (date(2027, 3, 1), 500000)])
        commande = self.env['purchase.order'].create({
            'partner_id': partner.id, 'date_order': AUJOURDHUI,
            'order_line': [Command.create({
                'product_id': produit.id, 'product_qty': 200,
                'price_unit': 1000, 'date_planned': date(2027, 1, 15),
                'tax_ids': [Command.clear()]})]})
        commande.button_confirm()
        # La commande de janvier couvre janvier, pas decembre.
        self.assertEqual([m for __, m in self._besoins(famille)],
                         [500000, 300000, 500000, 500000])

    def test_achats_courants_livraisons_en_retard_et_avoir(self):
        self._alimenter(self.banque_compte, 9000000)
        partner = self._partenaire('Beurrerie')
        categorie = self.env['product.category'].create({'name': 'Beurre'})
        produit = self.env['product.product'].create({
            'name': 'Transport beurre', 'type': 'service',
            'categ_id': categorie.id, 'purchase_method': 'purchase',
            'supplier_taxes_id': [Command.clear()]})
        famille = self._famille(
            name='Beurre', compte_charge_ids=False,
            categ_ids=[Command.set(categorie.ids)],
            methode='manuel', montant=250000)
        commande = self.env['purchase.order'].create({
            'partner_id': partner.id, 'date_order': AVANT,
            'order_line': [Command.create({
                'product_id': produit.id, 'product_qty': 100,
                'price_unit': 2000, 'date_planned': LUNDI
                - timedelta(days=10), 'tax_ids': [Command.clear()]})]})
        commande.button_confirm()
        # Rien n'est livre : la livraison en retard couvre cette semaine.
        self.assertEqual(self._besoins(famille)[0], (AUJOURDHUI, 50000))
        # 60 livrees la semaine passee : seules les 40 restantes couvrent.
        commande.order_line.qty_received = 60
        self.assertEqual(self._besoins(famille)[0], (AUJOURDHUI, 170000))
        # Un avoir sur une ancienne livraison n'augmente pas le besoin.
        avoir = self.env['account.move'].create({
            'move_type': 'in_refund', 'partner_id': partner.id,
            'invoice_date': AUJOURDHUI, 'date': AUJOURDHUI,
            'invoice_line_ids': [Command.create({
                'product_id': produit.id, 'quantity': 1,
                'price_unit': 90000, 'tax_ids': [Command.clear()]})]})
        avoir.action_post()
        self.assertEqual(self._besoins(famille)[0], (AUJOURDHUI, 170000))

    def test_familles_par_categorie_et_par_compte(self):
        """Les memes achats designes par leur categorie ici, par leur
        compte la : refuse, et signale s'ils apparaissent plus tard."""
        partner = self._partenaire('Moulins')
        categorie = self.env['product.category'].create({'name': 'Farines'})
        produit = self.env['product.product'].create({
            'name': 'Farine T55', 'categ_id': categorie.id,
            'supplier_taxes_id': [Command.clear()]})
        par_compte = self._famille(methode='manuel', montant=1000)
        valeurs = {'name': 'Farines', 'compte_charge_ids': False,
                   'categ_ids': [Command.set(categorie.ids)],
                   'methode': 'manuel', 'montant': 1000}
        par_categorie = self._famille(**valeurs)
        facture = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': partner.id,
            'invoice_date': LUNDI, 'date': LUNDI,
            'invoice_line_ids': [Command.create({
                'product_id': produit.id, 'quantity': 1,
                'price_unit': 500, 'tax_ids': [Command.clear()],
                'account_id': par_compte.compte_charge_ids.id})]})
        facture.action_post()
        self.assertTrue(self._plan().anomalie_ids.filtered(
            lambda a: 'deux fois' in (a.message or '')))
        par_categorie.active = False
        with self.assertRaises(ValidationError):
            self._famille(**dict(valeurs, name='Farines bis'))

    def test_achats_courants_controles(self):
        partner = self._partenaire('Station')
        with self.assertRaises(ValidationError):
            self._famille(compte_charge_ids=False)
        with self.assertRaises(ValidationError):
            self._famille(methode='manuel')
        famille = self._famille()
        with self.assertRaises(ValidationError):
            self._famille(name='Doublon')
        with self.assertRaises(ValidationError):
            self.env['tresorerie.recurrent'].create({
                'name': 'Carburant', 'partner_id': partner.id,
                'montant': 1000, 'compte_charge_ids': [Command.set(
                    famille.compte_charge_ids.ids)]})
        # Aucun achat connu : signale, sans flux.
        plan = self._plan()
        self.assertFalse(self._flux_de(plan, famille))
        self.assertTrue(plan.anomalie_ids.filtered(
            lambda a: 'Farine' in (a.message or '')))

    def test_famille_couvre_le_paiement(self):
        """Un achat au comptant d'une famille prevue n'est pas imprevu."""
        self._alimenter(self.banque_compte, 9000000)
        partner = self._partenaire('Moulins')
        self._famille(methode='manuel', montant=300000,
                      partner_ids=[Command.set(partner.ids)])
        self._geler(LUNDI)
        self._facture(partner, 290000, jour=AUJOURDHUI)
        self._payer(partner, 290000, AUJOURDHUI)
        self.assertFalse(self._imprevus(self._plan()))

    # ------------------------------------------------------------------
    # Export d'un scenario
    # ------------------------------------------------------------------
    def test_export_scenario(self):
        self._alimenter(self.banque_compte, 1000000)
        self._plan()
        scenario = self.env['tresorerie.scenario'].with_context(
            tresorerie_aujourdhui=AUJOURDHUI).create({
                'name': '=Camion & four', 'description': 'Hypothese haute',
                'ligne_ids': [Command.create({
                    'type': 'ajout', 'date': AUJOURDHUI + timedelta(days=5),
                    'sens': 'sortie', 'montant': 400000,
                    'libelle': 'Reparation'})]})
        with self.assertRaises(UserError):
            scenario.action_exporter_xlsx()
        scenario.with_user(self.raf).action_calculer()
        self.assertFalse(scenario.a_recalculer)
        lecteur = scenario.with_user(self.lecteur)
        self.assertIn(str(scenario.id), lecteur.action_exporter_xlsx()['url'])
        with zipfile.ZipFile(io.BytesIO(lecteur._export_xlsx())) as archive:
            textes = archive.read('xl/sharedStrings.xml').decode()
            feuille = archive.read('xl/worksheets/sheet1.xml').decode()
        self.assertIn('=Camion &amp; four', textes)
        self.assertIn(scenario._calcule_le(), textes)
        self.assertIn('Reparation', textes)
        self.assertNotIn('<f>', feuille)
        self.assertIn('600000', feuille)
        rapport = self.env['ir.actions.report'].with_user(self.lecteur)
        html = rapport._render_qweb_html(
            'plan_tresorerie.report_tresorerie_scenario',
            scenario.ids)[0].decode()
        self.assertIn('=Camion &amp; four', html)
        self.assertIn(scenario._calcule_le(), html)
        self.assertEqual(lecteur.action_imprimer()['type'],
                         'ir.actions.report')
        # Hypothese modifiee : l'ancien resultat ne s'exporte plus.
        scenario.ligne_ids.montant = 700000
        self.assertTrue(scenario.a_recalculer)
        with self.assertRaises(UserError):
            lecteur.action_exporter_xlsx()

    # ------------------------------------------------------------------
    # Roles distincts par societe
    # ------------------------------------------------------------------
    def test_roles_par_societe(self):
        autre = self.env['res.company'].create({
            'name': 'Societe B', 'currency_id': self.company.currency_id.id})
        tierce = self.env['res.company'].create({
            'name': 'Societe C', 'currency_id': self.company.currency_id.id})
        societes = self.company | autre | tierce
        for user in (self.raf, self.directeur, self.env.user):
            user.sudo().company_ids = [Command.set(societes.ids)]
        # Sans role par societe : le groupe vaut partout, comme avant.
        self.assertEqual([niveau(self.env, self.raf, c) for c in societes],
                         [2, 2, 2])
        Habilitation = self.env['tresorerie.habilitation'].sudo()
        Habilitation.create([
            {'user_id': self.raf.id, 'company_id': self.company.id,
             'role': 'raf'},
            {'user_id': self.raf.id, 'company_id': autre.id,
             'role': 'lecture'},
            {'user_id': self.directeur.id, 'company_id': autre.id,
             'role': 'direction'}])
        self.assertEqual([niveau(self.env, self.raf, c) for c in societes],
                         [2, 1, 0])
        self.assertTrue(a_le_role(self.env, GROUPE_RAF, self.company,
                                  self.raf))
        self.assertFalse(a_le_role(self.env, GROUPE_RAF, self.company | autre,
                                   self.raf))
        # Un role ne depasse pas le groupe.
        Habilitation.search([('user_id', '=', self.raf.id), (
            'company_id', '=', autre.id)]).role = 'direction'
        self.assertFalse(a_le_role(self.env, GROUPE_DIRECTION, autre,
                                   self.raf))
        Habilitation.search([('user_id', '=', self.raf.id), (
            'company_id', '=', autre.id)]).role = 'lecture'
        # La direction de B ne valide plus rien dans A.
        self.assertFalse(est_valideur(self.env, self.directeur, self.company))
        self.assertTrue(est_valideur(self.env, self.directeur, autre))
        self.assertNotIn(self.directeur, valideurs(self.env, self.company))
        self.assertIn(self.directeur, valideurs(self.env, autre))

        Plan = self.env['tresorerie.plan'].with_context(
            tresorerie_aujourdhui=AUJOURDHUI)
        plans = {c: Plan.with_company(c)._plan_courant(c) for c in societes}
        raf = Plan.with_user(self.raf).with_context(
            allowed_company_ids=societes.ids)
        # Lecture : A et B, jamais C.
        self.assertEqual(
            raf.search([('state', '=', 'courant')]).company_id,
            self.company | autre)
        with self.assertRaises(AccessError), mute_logger('odoo.models'):
            raf.browse(plans[tierce].id).read(['solde_fin'])
        # Calcul : A seulement.
        raf.browse(plans[self.company].id).action_actualiser()
        with self.assertRaises(UserError):
            raf.browse(plans[autre].id).action_actualiser()
        # Saisie : A seulement.
        Saisie = self.env['tresorerie.saisie'].with_user(self.raf) \
            .with_context(allowed_company_ids=societes.ids)
        valeurs = {'name': 'Achat', 'sens': 'sortie', 'montant': 1000,
                   'date': AUJOURDHUI, 'rubrique_id': self.env.ref(
                       'plan_tresorerie.rubrique_autres_decaissements').id}
        Saisie.create(dict(valeurs, company_id=self.company.id))
        with self.assertRaises(AccessError), mute_logger('odoo.models'):
            Saisie.create(dict(valeurs, company_id=autre.id))
        # Tableau de bord : lecture seule dans B, ferme dans C.
        donnees = raf.with_company(autre).get_tableau_bord()
        self.assertFalse(donnees['droits']['raf'])
        with self.assertRaises(AccessError):
            raf.with_company(tierce).get_tableau_bord()

    def test_role_reserve_aux_societes_de_l_utilisateur(self):
        autre = self.env['res.company'].create({'name': 'Societe D'})
        with self.assertRaises(ValidationError):
            self.env['tresorerie.habilitation'].sudo().create({
                'user_id': self.lecteur.id, 'company_id': autre.id,
                'role': 'lecture'})
        # Seul un administrateur donne les roles.
        with self.assertRaises(AccessError), mute_logger('odoo.models'):
            self.env['tresorerie.habilitation'].with_user(
                self.directeur).create({
                    'user_id': self.lecteur.id,
                    'company_id': self.company.id, 'role': 'raf'})

    # ------------------------------------------------------------------
    # Limites des roles par societe
    # ------------------------------------------------------------------
    def _deux_societes(self):
        """RAF et direction dans la societe principale, simples lecteurs
        dans l'autre."""
        autre = self.env['res.company'].create({
            'name': 'Societe B', 'currency_id': self.company.currency_id.id})
        societes = self.company | autre
        for user in (self.raf, self.directeur, self.directeur2):
            user.sudo().company_ids = [Command.set(societes.ids)]
        self.env.user.sudo().company_ids = [Command.link(autre.id)]
        return autre, self.env['tresorerie.habilitation'].sudo().create([
            {'user_id': user.id, 'company_id': societe.id, 'role': role}
            for user, niveaux in ((self.raf, ('raf', 'lecture')),
                                  (self.directeur, ('direction', 'lecture')))
            for societe, role in zip(societes, niveaux)])

    def test_fiche_deplacee_dans_une_autre_societe(self):
        autre, __ = self._deux_societes()
        contexte = {'allowed_company_ids': (self.company | autre).ids}
        famille = self._famille(methode='manuel', montant=1000)
        scenario = self.env['tresorerie.scenario'].create({'name': 'S'})
        with self.assertRaises(AccessError), mute_logger('odoo.models'):
            scenario.with_user(self.raf).with_context(
                **contexte).company_id = autre
        with self.assertRaises(UserError), mute_logger('odoo.models'), \
                self.env.cr.savepoint():
            famille.with_user(self.raf).with_context(
                **contexte).company_id = autre
        delegation = self.env['tresorerie.delegation'].with_user(
            self.directeur).with_context(**contexte).create({
                'delegant_id': self.directeur.id,
                'delegataire_id': self.raf.id,
                'company_id': self.company.id,
                'date_debut': AVANT, 'date_fin': date(2027, 12, 31)})
        with self.assertRaises(UserError), \
                mute_logger('odoo.models'):
            delegation.company_id = autre

    def test_delegation_sans_le_role_qui_la_fonde(self):
        autre, __ = self._deux_societes()
        jour = date.today()
        self.env['tresorerie.delegation'].sudo().create({
            'delegant_id': self.directeur.id, 'delegataire_id': self.raf.id,
            'company_id': self.company.id,
            'date_debut': jour - timedelta(days=2),
            'date_fin': jour + timedelta(days=2)})
        self.assertTrue(est_valideur(self.env, self.raf, self.company))
        self.assertIn(self.raf, valideurs(self.env, self.company))
        self.env['tresorerie.habilitation'].sudo().search([
            ('user_id', '=', self.directeur.id),
            ('company_id', '=', self.company.id)]).role = 'raf'
        self.assertFalse(est_valideur(self.env, self.raf, self.company))
        self.assertNotIn(self.raf, valideurs(self.env, self.company))

    def test_role_retire_plus_de_message(self):
        self.config.alertes_user_ids = [Command.set(
            (self.directeur | self.raf).ids)]
        self._alimenter(self.banque_compte, 500000)
        partner = self._partenaire('Sucre SA')
        self._facture(partner, 800000, echeance=AUJOURDHUI
                      + timedelta(days=10))
        plan = self._plan()
        self.assertIn(self.raf, plan.activity_ids.user_id)
        self.assertIn(self.raf.partner_id, plan.message_partner_ids)
        autre = self.env['res.company'].create({'name': 'Societe B'})
        self.raf.sudo().company_ids = [Command.link(autre.id)]
        self.env['tresorerie.habilitation'].sudo().create({
            'user_id': self.raf.id, 'company_id': autre.id, 'role': 'raf'})
        self.assertNotIn(self.raf.partner_id, plan.message_partner_ids)
        self.assertNotIn(self.raf, plan.activity_ids.user_id)
        self.assertIn(self.directeur, plan.activity_ids.user_id)
        self._facture(partner, 600000, echeance=AUJOURDHUI
                      + timedelta(days=2))
        plan = self._plan()
        message = plan.message_ids.filtered(
            lambda m: m.message_type == 'comment')[:1]
        self.assertIn(self.directeur.partner_id, message.notified_partner_ids)
        self.assertNotIn(self.raf.partner_id, message.notified_partner_ids)

    def test_lecteur_sans_droit_comptable(self):
        self._alimenter(self.banque_compte, 500000)
        facture = self._facture(self._partenaire('Huile SA'), 80000)
        flux = self._flux_de(self._plan(), facture).with_user(self.lecteur)
        flux.invalidate_recordset()
        valeurs = flux.read(['reportable', 'statut_report', 'date_proposee',
                             'libelle'])[0]
        self.assertTrue(valeurs['reportable'])

    def test_solde_reel_recalcule_plus_tard(self):
        """Un cheque emis dans la semaine et debite la suivante reste deduit
        quand l'analyse est recalculee apres son rapprochement."""
        self._alimenter(self.banque_compte, 1000000)
        lundi = LUNDI - timedelta(days=7)
        version = self._geler(lundi)
        facture = self._facture(self._partenaire('Lait SA'), 400000,
                                jour=AVANT, echeance=lundi)
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=facture.ids).create({
                'payment_date': LUNDI - timedelta(days=3),
                'journal_id': self.banque_journal.id})._create_payments()
        attente = self.env['account.move.line'].search([
            ('account_id', '=', self.attente_sortant.id),
            ('parent_state', '=', 'posted')])
        debit = self._ecriture([(self.attente_sortant, 400000, None),
                                (self.banque_compte, -400000, None)],
                               LUNDI + timedelta(days=1))
        (attente | debit.line_ids.filtered(
            lambda l: l.account_id == self.attente_sortant)).reconcile()
        action = version.with_user(self.raf).action_analyser_ecarts()
        ecart = self.env['tresorerie.ecart'].browse(action['res_id'])
        self.assertEqual(ecart.total_reel, -400000)
        self.assertEqual(ecart.solde_reel, 600000)
        self.assertEqual(ecart.nb_imprevus, 1)

    def test_ligne_de_credit_creee_depuis_le_compte(self):
        """Le compte vient du contexte : le role exige est celui de sa
        societe."""
        Ligne = self.env['tresorerie.ligne.credit'].with_context(
            default_compte_id=self.uba.id)
        valeurs = {'name': 'Decouvert', 'plafond': 1000000,
                   'date_debut': AVANT, 'state': 'confirmee'}
        self.assertEqual(Ligne.with_user(self.raf).create(
            dict(valeurs)).state, 'simulation')
        self.assertEqual(Ligne.with_user(self.directeur).create(
            dict(valeurs)).state, 'confirmee')

    def test_commande_en_euros(self):
        euro = self.env.ref('base.EUR')
        euro.active = True
        monnaie = self.company.currency_id
        attendu = 100 * (self.config.taux_eur if monnaie.name in (
            'XOF', 'XAF') else euro._convert(
                1.0, monnaie, self.company, AUJOURDHUI, round=False))
        produit = self.env['product.product'].create({
            'name': 'Piece de four', 'type': 'service',
            'purchase_method': 'purchase',
            'supplier_taxes_id': [Command.clear()]})
        commande = self.env['purchase.order'].create({
            'partner_id': self._partenaire('Fours SARL').id,
            'currency_id': euro.id, 'date_order': AVANT,
            'order_line': [Command.create({
                'product_id': produit.id, 'product_qty': 1,
                'price_unit': 100, 'date_planned': AUJOURDHUI
                + timedelta(days=3), 'tax_ids': [Command.clear()]})]})
        commande.button_confirm()
        self.assertAlmostEqual(self._montant(self._plan(), commande),
                               -attendu, delta=1)

    def test_mois_plus_long_que_l_horizon(self):
        self._alimenter(self.banque_compte, 1000000, jour=date(2026, 10, 1))
        self.config.nb_semaines = 4
        version = self._geler(date(2026, 11, 2))
        self.assertLess(version.date_fin, date(2026, 11, 30))
        with self.assertRaises(UserError):
            version.with_user(self.raf).action_analyser_mois()
        self._geler(date(2026, 12, 7))
        self.assertFalse(self.env['tresorerie.ecart'].search([
            ('company_id', '=', self.company.id),
            ('type_periode', '=', 'mois')]))
