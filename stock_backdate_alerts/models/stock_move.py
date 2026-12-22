# -*- coding: utf-8 -*-
from odoo import models, _
from odoo.exceptions import AccessError

from .stock_move_line import check_backdate


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _get_backdate(self):
        """Retourne la date d'antidatage la plus pertinente pour ce move,
        en cherchant sur ses move_lines."""
        self.ensure_one()
        bd_lines = self.move_line_ids.filtered('date_backdating')
        if bd_lines:
            return bd_lines[0].date_backdating
        return False

    def _update_svl_create_date(self):
        """Met a jour la create_date des stock.valuation.layer pour qu'elles
        reprennent la date du move (antidatee)."""
        if 'stock.valuation.layer' not in self.env.registry.models:
            return
        SVL = self.env['stock.valuation.layer'].sudo()
        layers = SVL.search([('stock_move_id', 'in', self.ids)])
        for move in self:
            move_layers = layers.filtered(lambda l: l.stock_move_id == move)
            for layer in move_layers:
                self.env.cr.execute(
                    "UPDATE stock_valuation_layer SET create_date = %s WHERE id = %s",
                    (move.date, layer.id),
                )

    def _action_done(self, cancel_backorder=False):
        # 1) Capture les backdates AVANT super (au cas ou super modifie les lignes)
        backdate_map = {}
        for move in self:
            bd = move._get_backdate()
            if bd:
                backdate_map[move.id] = bd

        if not backdate_map:
            return super()._action_done(cancel_backorder=cancel_backorder)

        # 2) Verifie le droit
        if not self.env.user.has_group(
            'stock_backdate_alerts.group_stock_backdate'
        ):
            raise AccessError(_(
                "Vous n'avez pas le droit d'antidater des operations de stock. "
                "Contactez votre administrateur (groupe 'Stock / Antidatage')."
            ))

        # 3) Appel super avec contexte (pour la compta et force_period_date)
        earliest = min(backdate_map.values())
        check_backdate(earliest)
        self_ctx = self.with_context(
            date_backdating=earliest,
            force_period_date=earliest.date(),
        )
        moves_done = super(StockMove, self_ctx)._action_done(
            cancel_backorder=cancel_backorder
        )

        # 4) Force la date sur chaque move et move_line
        all_moves = (moves_done | self).filtered(lambda m: m.id in backdate_map)
        for move in all_moves:
            bd = backdate_map.get(move.id) or move._get_backdate()
            if not bd:
                continue
            move.write({'date': bd})
            if move.move_line_ids:
                move.move_line_ids.write({
                    'date': bd,
                    'date_backdating': bd,
                })

        # 5) Met a jour les SVL (date chronologique pour FIFO/AVCO)
        all_moves._update_svl_create_date()

        return moves_done

    def _account_entry_move(self, qty, description, svl_id, cost):
        """Force la date sur l'ecriture comptable generee."""
        am_vals = super()._account_entry_move(qty, description, svl_id, cost)
        date_backdating = self.env.context.get('date_backdating', False)
        if date_backdating and am_vals:
            backdate_d = date_backdating.date() if hasattr(date_backdating, 'date') else date_backdating
            for vals in am_vals:
                vals['date'] = backdate_d
        return am_vals
