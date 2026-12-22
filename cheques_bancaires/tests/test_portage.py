# -*- coding: utf-8 -*-
"""Portage de tresorerie : jeu de tests T1 a T6 de la note de parametrage.

Les cheques sont tires par la societe sur ses propres carnets, pour le
compte d'un mandant. Le compte de mandat (473110) est la contrepartie de
chaque paiement ; le compte de paiement de la methode « Cheques » (521203)
attend le debit du releve.
"""
import base64

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install')
class TestPortage(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env['account.account']
        cls.compte_mandat = Account.create({
            'code': '473110',
            'name': 'SOPAI - Mandant - Fonds detenus',
            'account_type': 'liability_current',
            'reconcile': True,
        })
        cls.compte_sortant = Account.create({
            'code': '521203',
            'name': 'Paiements sortants en suspens UBA',
            'account_type': 'asset_current',
            'reconcile': True,
        })
        cls.uba = cls.env['account.journal'].create({
            'name': 'UBA',
            'code': 'UBAT',
            'type': 'bank',
            'contrepartie_libre': True,
        })
        cls.methode_cheque = cls.uba.outbound_payment_method_line_ids \
            .filtered(lambda l: l.code == 'check_printing')
        cls.methode_cheque.payment_account_id = cls.compte_sortant

        cls.sopai = cls.env['res.partner'].create({'name': 'SOPAI'})
        cls.premium = cls.env['res.partner'].create(
            {'name': 'PREMIUM PLUS TRADING'})
        cls.pados = cls.env['res.partner'].create({'name': 'PADOS'})

        Carnet = cls.env['cheque.carnet']
        cls.carnet_barre = Carnet.create({
            'name': 'Portage SOPAI - barre',
            'journal_id': cls.uba.id,
            'numero_debut': '9833676',
            'nombre': 100,
            'type_cheque': 'barre',
            'pour_compte_de_id': cls.sopai.id,
            'compte_mandat_id': cls.compte_mandat.id,
        })
        cls.carnet_porteur = Carnet.create({
            'name': 'Portage SOPAI - au porteur',
            'journal_id': cls.uba.id,
            'numero_debut': '9832876',
            'nombre': 100,
            'type_cheque': 'porteur',
            'pour_compte_de_id': cls.sopai.id,
            'compte_mandat_id': cls.compte_mandat.id,
        })
        cls.carnet_propre = Carnet.create({
            'name': 'OLA HOLDING - propre',
            'journal_id': cls.uba.id,
            'numero_debut': '1000001',
            'nombre': 10,
        })
        (cls.carnet_barre | cls.carnet_porteur | cls.carnet_propre) \
            .action_generer_cheques()

    # ------------------------------------------------------------------ outils
    def _cheque(self, numero):
        return self.env['cheque.bancaire'].search([
            ('numero', '=', numero), ('journal_id', '=', self.uba.id)])

    def _paiement(self, partenaire, montant, numero, **valeurs):
        return self.env['account.payment'].create({
            'payment_type': 'outbound',
            'partner_type': 'supplier',
            'partner_id': partenaire.id,
            'amount': montant,
            'journal_id': self.uba.id,
            'payment_method_line_id': self.methode_cheque.id,
            'cheque_id': self._cheque(numero).id,
            'memo': 'OP-2026-001 / CHQ %s / %s / P00789'
                    % (numero, partenaire.name),
            **valeurs,
        })

    def _assistant(self, cheque, operation, **valeurs):
        return self.env['cheque.annulation.wizard'].with_context(
            default_cheque_id=cheque.id,
            default_operation=operation,
        ).create({'motif': 'mal_libelle', **valeurs})

    # ------------------------------------------------------------------ T1
    def test_t1_carnets_portage(self):
        self.assertEqual(self.carnet_barre.nb_disponibles, 100)
        self.assertEqual(self.carnet_barre.numero_fin, '9833775')
        self.assertEqual(self.carnet_porteur.numero_fin, '9832975')
        cheque = self._cheque('9833687')
        self.assertEqual(cheque.state, 'disponible')
        self.assertEqual(cheque.type_cheque, 'barre')
        self.assertEqual(cheque.pour_compte_de_id, self.sopai)
        self.assertEqual(self._cheque('9832889').type_cheque, 'porteur')
        self.assertFalse(self._cheque('1000001').pour_compte_de_id)

    # ------------------------------------------------------------------ T2
    def test_t2_numero_conserve_et_ecriture(self):
        # Numerotation geree par Odoo : c'est la configuration qui ecrasait
        # le numero choisi le 09/10.
        self.uba.write({
            'check_manual_sequencing': True,
            'check_next_number': '00042',
        })
        paiement = self._paiement(self.premium, 1250000, '9833687')
        self.assertEqual(paiement.destination_account_id, self.compte_mandat,
                         "le carnet de portage impose le compte de mandat")
        self.assertEqual(paiement.check_number, '9833687')
        self.assertEqual(self._cheque('9833687').state, 'affecte')

        paiement.action_post()

        self.assertEqual(paiement.check_number, '9833687')
        self.assertEqual(self.uba.check_sequence_id.number_next_actual, 42,
                         "la sequence du journal n'est pas consommee")
        self.assertEqual(self._cheque('9833687').state, 'emis')
        self.assertEqual(paiement.state, 'in_process')
        self.assertRecordValues(
            paiement.move_id.line_ids.sorted('balance'),
            [
                {'account_id': self.compte_sortant.id, 'balance': -1250000.0},
                {'account_id': self.compte_mandat.id, 'balance': 1250000.0},
            ])

    # ------------------------------------------------------------------ T3
    def test_t3_porteur_et_decharge(self):
        paiement = self._paiement(self.pados, 450000, '9832889')
        paiement.action_post()
        cheque = self._cheque('9832889')
        self.assertEqual(cheque.type_cheque, 'porteur')
        self.assertTrue(cheque.decharge_manquante)

        cheque.write({
            'decharge_fichier': base64.b64encode(b'decharge signee'),
            'decharge_nom_fichier': 'decharge.pdf',
            'decharge_date': fields.Date.today(),
            'decharge_signataire': 'Agent PADOS',
        })
        self.assertFalse(cheque.decharge_manquante)
        self.assertFalse(self._cheque('9833689').decharge_requise,
                         "un cheque barre n'exige pas de decharge")

    # ------------------------------------------------------------------ T4
    def test_t4_rapprochement_par_numero(self):
        paiement = self._paiement(self.premium, 1250000, '9833687')
        paiement.action_post()

        ligne = self.env['account.bank.statement.line'].create({
            'journal_id': self.uba.id,
            'date': fields.Date.today(),
            'payment_ref': 'CHEQUE 9833687',
            'amount': -1250000,
            'numero_cheque': '9833687',
        })
        self.assertEqual(ligne._rapprocher_par_cheque(), 'lettre')

        self.assertEqual(self._cheque('9833687').state, 'encaisse')
        self.assertTrue(ligne.is_reconciled)
        self.assertEqual(paiement.state, 'paid')

    def test_t4_rapprochement_ecran_standard_puis_annulation(self):
        """Le comptable rapproche dans l'ecran standard, puis se ravise : le
        cheque suit, sans passer par le bouton du module."""
        paiement = self._paiement(self.premium, 1250000, '9833687')
        paiement.action_post()
        cheque = self._cheque('9833687')
        ligne = self.env['account.bank.statement.line'].create({
            'journal_id': self.uba.id,
            'date': fields.Date.today(),
            'payment_ref': 'CHQ 9833687',
            'amount': -1250000,
        })
        attente = paiement.move_id.line_ids.filtered(
            lambda l: l.account_id == self.compte_sortant)

        ligne.set_line_bank_statement_line(attente.ids)

        self.assertTrue(ligne.is_reconciled)
        self.assertEqual(paiement.state, 'paid')
        self.assertEqual(cheque.state, 'encaisse')
        self.assertEqual(cheque.statement_line_id, ligne)
        self.assertEqual(ligne.cheque_id, cheque)

        ligne.action_undo_reconciliation()

        self.assertTrue(paiement.exists(), "le paiement n'est pas supprime")
        self.assertEqual(paiement.state, 'in_process')
        self.assertEqual(cheque.state, 'emis')
        self.assertFalse(cheque.statement_line_id)

    def test_cheque_propre_pas_encaisse_par_la_facture(self):
        """Une facture soldee rend le paiement « paye » sans passage en
        banque : le cheque, lui, reste en circulation."""
        facture = self.init_invoice(
            'in_invoice', partner=self.premium, amounts=[1000], post=True)
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=facture.ids,
        ).create({
            'journal_id': self.uba.id,
            'payment_method_line_id': self.methode_cheque.id,
            'cheque_id': self._cheque('1000003').id,
        }).action_create_payments()
        self.assertIn(facture.payment_state, ('in_payment', 'paid'))
        self.assertEqual(self._cheque('1000003').state, 'emis')

    # ------------------------------------------------------------------ T5
    def test_t5_annuler_avant_validation(self):
        paiement = self._paiement(self.premium, 300000, '9833682')
        ancien = self._cheque('9833682')

        assistant = self._assistant(ancien, 'annuler', pv_fichier=base64.b64encode(b'PV'),
                                    pv_nom_fichier='pv.pdf')
        self.assertEqual(assistant.nouveau_cheque_id.numero, '9833683',
                         "le remplacant propose suit le cheque annule")
        assistant.action_valider()

        nouveau = self._cheque('9833683')
        self.assertEqual(ancien.state, 'annule')
        self.assertEqual(ancien.payment_origine_id, paiement)
        self.assertEqual(ancien.remplace_par_id, nouveau)
        self.assertTrue(ancien.pv_fichier)
        self.assertEqual(paiement.cheque_id, nouveau)
        self.assertEqual(nouveau.state, 'affecte')

        paiement.action_post()
        self.assertEqual(paiement.check_number, '9833683')
        self.assertEqual(ancien.state, 'annule')
        self.assertFalse(any('9833682' in (l.name or '')
                             for l in paiement.move_id.line_ids))

    def test_annuler_un_cheque_vierge(self):
        """Reprise : un cheque gache sans paiement garde son numero."""
        cheque = self._cheque('9832881')
        self._assistant(cheque, 'annuler').action_valider()
        self.assertEqual(cheque.state, 'annule')
        self.assertEqual(cheque.motif, 'mal_libelle')

    # ------------------------------------------------------------------ T6
    def test_t6_rejet_puis_remplacement_meme_paiement(self):
        paiement = self._paiement(self.premium, 780000, '9833691')
        paiement.action_post()
        ancien = self._cheque('9833691')
        ecriture = paiement.move_id

        self._assistant(ancien, 'rejeter', motif='chiffres_lettres') \
            .action_valider()

        nouveau = self._cheque('9833692')
        self.assertEqual(ancien.state, 'rejete')
        self.assertEqual(ancien.remplace_par_id, nouveau)
        self.assertEqual(nouveau.state, 'emis')
        self.assertEqual(nouveau.payment_id, paiement)
        self.assertEqual(paiement.check_number, '9833692')
        self.assertIn('9833692', paiement.memo)
        self.assertEqual(paiement.move_id, ecriture,
                         "l'ecriture d'origine est conservee")
        self.assertEqual(paiement.destination_account_id, self.compte_mandat)
        self.assertTrue(all('9833691' not in (l.name or '')
                            for l in ecriture.line_ids))

    def test_annuler_cheque_remis_sans_remplacement(self):
        paiement = self._paiement(self.premium, 780000, '9833688')
        paiement.action_post()
        self._assistant(self._cheque('9833688'), 'annuler', remplacer=False) \
            .action_valider()
        self.assertEqual(self._cheque('9833688').state, 'annule')
        self.assertEqual(paiement.state, 'canceled')

    # ------------------------------------------------------------------ controles
    def test_cheque_portage_impose_le_compte_de_mandat(self):
        paiement = self._paiement(self.premium, 100000, '9833700')
        paiement.destination_account_id = \
            self.premium.property_account_payable_id
        with self.assertRaises(UserError):
            paiement.action_post()

    def test_compte_de_mandat_exige_un_cheque_de_portage(self):
        paiement = self._paiement(self.premium, 100000, '1000001')
        self.assertNotEqual(paiement.destination_account_id, self.compte_mandat)
        paiement.destination_account_id = self.compte_mandat
        with self.assertRaises(UserError):
            paiement.action_post()

    def test_cheque_propre_paie_une_facture(self):
        paiement = self._paiement(self.premium, 100000, '1000002')
        paiement.action_post()
        self.assertEqual(paiement.destination_account_id,
                         self.premium.property_account_payable_id)
        self.assertEqual(paiement.check_number, '1000002')

    def test_portage_refuse_sur_une_facture_de_la_societe(self):
        """Le cheque de portage n'est pas propose par l'assistant de
        paiement ; force quand meme, il est refuse a la validation."""
        facture = self.init_invoice(
            'in_invoice', partner=self.premium, amounts=[1000], post=True)
        assistant = self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=facture.ids,
        ).create({
            'journal_id': self.uba.id,
            'payment_method_line_id': self.methode_cheque.id,
            'cheque_id': self._cheque('9833710').id,
        })
        with self.assertRaises(UserError):
            assistant.action_create_payments()
