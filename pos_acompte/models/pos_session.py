# -*- coding: utf-8 -*-
"""Comptabilisation des acomptes à la CLÔTURE de la session de caisse.

Pendant la session, un acompte encaissé en espèces entre simplement dans le
tiroir (mouvement de caisse) : il fait partie de la recette du jour et il est
attendu au décompte. AUCUNE écriture comptable n'est passée à ce moment.

À la clôture, Odoo passe les écritures de la session ; les acomptes suivent :
    Débit trésorerie (571 via le compte transitoire du journal de caisse)
    Crédit 419100 Clients, avances et acomptes reçus

Au retrait de la commande, la vente est facturée et réglée par le mode de
paiement « Acompte » (compte d'encaissements en attente = 419100) : la clôture
solde alors l'avance par le compte client :
    Débit 419100 / Crédit 411 Clients
"""
import logging

from odoo import fields, models

_logger = logging.getLogger(__name__)


class PosSession(models.Model):
    _inherit = 'pos.session'

    acompte_ids = fields.One2many('pos.acompte', 'session_id',
                                  string="Acomptes encaissés")
    acompte_refund_ids = fields.One2many('pos.acompte', 'refund_session_id',
                                         string="Acomptes remboursés")

    def _validate_session(self, *args, **kwargs):
        """Les écritures d'acomptes sont générées avec celles de la clôture,
        puis le compte d'avances est lettré client par client."""
        for session in self:
            session.sudo()._post_acompte_moves()
        result = super()._validate_session(*args, **kwargs)
        for session in self:
            session.sudo()._reconcile_acompte_advances()
        return result

    def _acompte_partners(self):
        """Clients touchés par la session : acomptes versés ou remboursés, et
        acomptes imputés sur une vente."""
        self.ensure_one()
        partners = self.acompte_ids.mapped('partner_id')
        partners |= self.acompte_refund_ids.mapped('partner_id')
        payments = self.order_ids.mapped('payment_ids').filtered(
            lambda p: p.payment_method_id.is_acompte)
        partners |= payments.mapped('acompte_id.partner_id')
        partners |= payments.mapped('pos_order_id.partner_id')
        return partners

    def _reconcile_acompte_advances(self):
        """Lettre le compte d'avances clients dès la clôture : l'acompte versé
        (crédit) part avec son imputation sur la vente (débit).

        Un échec de lettrage ne doit JAMAIS empêcher de fermer la caisse : il
        est journalisé, le comptable lettrera à la main."""
        self.ensure_one()
        account = self.company_id.pos_acompte_account_id
        if not account or not account.reconcile:
            return
        AccountMoveLine = self.env['account.move.line']
        for partner in self._acompte_partners():
            if not partner:
                continue
            lines = AccountMoveLine.search([
                ('account_id', '=', account.id),
                ('partner_id', '=', partner.id),
                ('parent_state', '=', 'posted'),
                ('reconciled', '=', False),
                ('company_id', '=', self.company_id.id),
            ])
            if len(lines) < 2 or not any(l.debit for l in lines) \
                    or not any(l.credit for l in lines):
                continue
            try:
                with self.env.cr.savepoint():
                    lines.reconcile()
            except Exception:
                _logger.exception(
                    "Acomptes : lettrage du compte %s impossible pour %s ; "
                    "à lettrer manuellement.", account.display_name,
                    partner.display_name)

    def _post_acompte_moves(self):
        """Comptabilise les acomptes encaissés et remboursés dans la session."""
        self.ensure_one()
        for acompte in self.acompte_ids.filtered(lambda a: not a.move_id):
            acompte._post_deposit_move()
        for acompte in self.acompte_refund_ids.filtered(
                lambda a: (a.amount_refunded or 0.0)
                > (a.refund_amount_posted or 0.0)):
            acompte._post_refund_move()

    # ------------------------------------------------------------------
    # Récapitulatif en caisse
    # ------------------------------------------------------------------
    # Un acompte ne crée aucune commande POS — c'est ce qui évite le reçu
    # normalisé — et seuls les acomptes en ESPÈCES génèrent une ligne de
    # caisse (voir ``pos.acompte._register_cash_in``). Les acomptes réglés
    # par Mobile Money, MOOV ou chèque n'ont donc aucune existence côté
    # session : le récapitulatif des modes de paiement se construit à partir
    # des ``pos.payment``, qui n'existent pas ici. Ce récapitulatif comble ce
    # trou. Il est purement informatif : aucune écriture, aucun impact sur le
    # fonds de caisse attendu.

    def _acompte_recap(self):
        """Acomptes de la session, groupés par mode de paiement.

        Les acomptes espèces sont isolés des autres : ils sont déjà compris
        dans le fonds de caisse attendu, alors qu'aucun total de session ne
        reprend les autres."""
        self.ensure_one()
        by_method = {}
        for acompte in self.acompte_ids:
            method = acompte.payment_method_id
            entry = by_method.setdefault(method.id, {
                'method': method.display_name or '—',
                'is_cash': method.is_cash_count,
                'count': 0,
                'amount': 0.0,
            })
            entry['count'] += 1
            entry['amount'] += acompte.amount
        lines = sorted(by_method.values(),
                       key=lambda l: (not l['is_cash'], l['method']))
        total_cash = sum(l['amount'] for l in lines if l['is_cash'])
        total_other = sum(l['amount'] for l in lines if not l['is_cash'])
        return {
            'lines': lines,
            'total': total_cash + total_other,
            'total_cash': total_cash,
            'total_other': total_other,
            'count': len(self.acompte_ids),
        }

    def _acompte_detail(self):
        """Détail des acomptes de la session, pour affichage en caisse."""
        self.ensure_one()
        return [{
            'name': acompte.name,
            'partner': acompte.partner_id.display_name or '—',
            'method': acompte.payment_method_id.display_name or '—',
            'is_cash': acompte.payment_method_id.is_cash_count,
            'amount': acompte.amount,
            'residual': acompte.amount_residual,
            'pickup': (acompte.date_pickup
                       and acompte.date_pickup.strftime('%d/%m/%Y') or ''),
        } for acompte in self.acompte_ids.sorted(lambda a: (a.date, a.id))]

    def get_acompte_session_recap(self):
        """Point d'entrée du point de vente : récapitulatif et détail."""
        self.ensure_one()
        return {
            'session': self.name,
            'recap': self._acompte_recap(),
            'detail': self._acompte_detail(),
        }
