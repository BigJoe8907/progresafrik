# -*- coding: utf-8 -*-
from datetime import date, timedelta

from freezegun import freeze_time

from odoo import Command

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

AUJOURDHUI = date(2026, 12, 16)  # un mercredi : semaine du 14 au 20/12
AVANT = date(2026, 12, 1)        # avant la semaine en cours
LUNDI = date(2026, 12, 14)


class TresorerieCase(AccountTestInvoicingCommon):
    """Societe, comptes, utilisateurs et outils communs aux tests du plan
    de tresorerie (chiffres fictifs)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context,
                                       tresorerie_aujourdhui=AUJOURDHUI))
        cls.company = cls.env.company
        # L'utilisateur comptable de test parametre la tresorerie.
        cls.env.user.write({'group_ids': [Command.link(cls.env.ref(
            'plan_tresorerie.group_tresorerie_direction').id)]})
        cls.company.partner_id.tz = 'Africa/Porto-Novo'
        Account = cls.env['account.account']
        cls.capital = Account.create({
            'code': '101900', 'name': 'Capital test',
            'account_type': 'equity'})
        cls.banque_journal = cls.company_data['default_journal_bank']
        cls.banque_compte = cls.banque_journal.default_account_id
        cls.attente_sortant = Account.create({
            'code': '521900', 'name': 'Paiements sortants en attente',
            'account_type': 'asset_current', 'reconcile': True})
        cls.attente_entrant = Account.create({
            'code': '521901', 'name': 'Paiements entrants en attente',
            'account_type': 'asset_current', 'reconcile': True})
        cls.banque_journal.outbound_payment_method_line_ids \
            .payment_account_id = cls.attente_sortant
        cls.banque_journal.inbound_payment_method_line_ids \
            .payment_account_id = cls.attente_entrant
        cls.caisse_compte = cls.company_data['default_journal_cash'] \
            .default_account_id
        cls.transit = Account.create({
            'code': '585900', 'name': 'Virements de fonds test',
            'account_type': 'asset_current', 'reconcile': True})

        Compte = cls.env['tresorerie.compte']
        cls.uba = Compte.create({
            'name': 'UBA', 'type': 'banque',
            'account_id': cls.banque_compte.id,
            'journal_ids': [Command.set(cls.banque_journal.ids)],
            'compte_attente_ids': [Command.set(
                (cls.attente_sortant | cls.attente_entrant).ids)],
        })
        cls.caisse = Compte.create({
            'name': 'Caisse', 'type': 'caisse',
            'account_id': cls.caisse_compte.id,
        })
        cls.compte_transit = Compte.create({
            'name': 'Transit', 'type': 'transit',
            'account_id': cls.transit.id,
        })
        cls.config = cls.env['tresorerie.config']._pour_societe(cls.company)

        groupe = 'plan_tresorerie.group_tresorerie_'
        base = cls.env.ref('base.group_user')
        Users = cls.env['res.users'].with_context(no_reset_password=True)

        def utilisateur(login, niveau):
            return Users.create({
                'name': login, 'login': login,
                'company_id': cls.company.id,
                'company_ids': [Command.set(cls.company.ids)],
                'group_ids': [Command.set(
                    (base | cls.env.ref(groupe + niveau)
                     | cls.env.ref('account.group_account_invoice')
                     | cls.env.ref('base.group_partner_manager')).ids)],
            })
        cls.raf = utilisateur('raf_treso', 'raf')
        cls.directeur = utilisateur('dg_treso', 'direction')
        cls.directeur2 = utilisateur('dga_treso', 'direction')
        # Comptable sans role de tresorerie.
        cls.comptable = Users.create({
            'name': 'compta_treso', 'login': 'compta_treso',
            'company_id': cls.company.id,
            'company_ids': [Command.set(cls.company.ids)],
            'group_ids': [Command.set((base | cls.env.ref(
                'account.group_account_invoice') | cls.env.ref(
                'base.group_partner_manager')).ids)],
        })
        # Lecteur sans aucun droit comptable (commissaire aux comptes).
        cls.lecteur = Users.create({
            'name': 'cac_treso', 'login': 'cac_treso',
            'company_id': cls.company.id,
            'company_ids': [Command.set(cls.company.ids)],
            'group_ids': [Command.set((base | cls.env.ref(
                groupe + 'lecture')).ids)],
        })

    # ------------------------------------------------------------------
    # Outils
    # ------------------------------------------------------------------
    def _plan(self):
        return self.env['tresorerie.plan'].with_context(
            tresorerie_aujourdhui=AUJOURDHUI)._plan_courant(self.company)

    def _ecriture(self, lignes, jour=AVANT):
        move = self.env['account.move'].create({
            'move_type': 'entry',
            'date': jour,
            'journal_id': self.company_data['default_journal_misc'].id,
            'line_ids': [Command.create({
                'account_id': compte.id, 'debit': max(m, 0.0),
                'credit': max(-m, 0.0), 'partner_id': partner.id
                if partner else False, 'name': 'test'})
                for compte, m, partner in lignes],
        })
        move.action_post()
        return move

    def _alimenter(self, compte, montant, jour=AVANT):
        return self._ecriture([(compte, montant, None),
                               (self.capital, -montant, None)], jour)

    def _facture(self, partner, montant, jour=AUJOURDHUI, echeance=None):
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': partner.id,
            'invoice_date': jour,
            'date': jour,
            'invoice_date_due': echeance or jour + timedelta(days=10),
            'invoice_line_ids': [Command.create({
                'name': 'prestation', 'quantity': 1, 'price_unit': montant,
                'tax_ids': [Command.clear()]})],
        })
        bill.action_post()
        return bill

    def _montant(self, plan, source):
        return sum(self._flux_de(plan, source).mapped('montant'))

    def _flux_de(self, plan, source):
        ref = '%s,%s' % (source._name, source.id)
        return plan.flux_ids.filtered(
            lambda f: f.source_ref and '%s,%s' % (
                f.source_ref._name, f.source_ref.id) == ref)

    def _caisse_pos(self):
        """Une boutique encaissant en especes sur la caisse suivie."""
        self.env.user.write({'group_ids': [Command.link(
            self.env.ref('point_of_sale.group_pos_manager').id)]})
        recevable = self.env['account.account'].create({
            'code': '411390', 'name': 'Clients point de vente test',
            'account_type': 'asset_receivable', 'reconcile': True})
        especes = self.env['pos.payment.method'].create({
            'name': 'Especes boutique',
            'journal_id': self.company_data['default_journal_cash'].id,
            'receivable_account_id': recevable.id,
        })
        produit = self.env['product.product'].create({
            'name': 'Pain', 'type': 'service', 'available_in_pos': True,
            'list_price': 1.0, 'taxes_id': [Command.clear()]})
        config = self.env['pos.config'].create({
            'name': 'Boutique test',
            'payment_method_ids': [Command.set(especes.ids)],
        })
        return config, especes, produit

    def _session(self, config, especes, produit, montants, ouverture,
                 cloture=None):
        """Ouvre une session a ``ouverture`` (UTC), y encaisse ``montants``
        en especes et la cloture a ``cloture`` si elle est donnee."""
        with freeze_time(ouverture):
            config.open_ui()
            session = config.current_session_id
            session.set_opening_control(
                session.cash_register_balance_start, None)
            for montant in montants:
                commande = self.env['pos.order'].create({
                    'session_id': session.id,
                    'company_id': self.company.id,
                    'amount_total': montant, 'amount_tax': 0,
                    'amount_paid': 0, 'amount_return': 0,
                    'lines': [Command.create({
                        'product_id': produit.id, 'qty': 1,
                        'price_unit': montant, 'price_subtotal': montant,
                        'price_subtotal_incl': montant,
                        'tax_ids': [Command.clear()]})],
                })
                contexte = {'active_id': commande.id,
                            'active_ids': commande.ids}
                self.env['pos.make.payment'].with_context(**contexte).create({
                    'payment_method_id': especes.id, 'amount': montant,
                }).with_context(**contexte).check()
        if cloture:
            self._cloturer(session, cloture)
        return session

    def _cloturer(self, session, moment):
        with freeze_time(moment):
            session.post_closing_cash_details(
                session.cash_register_balance_start
                + sum(session.order_ids.payment_ids.mapped('amount')))
            resultat = session.close_session_from_ui()
        self.assertTrue(resultat.get('successful'), resultat)
        self.assertEqual(session.state, 'closed')

