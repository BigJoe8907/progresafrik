# -*- coding: utf-8 -*-
from odoo import api, fields, models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    date_backdating = fields.Datetime(
        string="Date d'effet (antidatage)",
        help="Date d'effet appliquee aux operations. "
             "Calculee depuis les lignes d'operation : valeur unique si "
             "toutes les operations partagent la meme date, sinon vide.",
        compute='_compute_date_backdating',
        store=True,
    )

    @api.depends('move_line_ids.date_backdating')
    def _compute_date_backdating(self):
        for picking in self:
            dates = [d for d in picking.move_line_ids.mapped('date_backdating') if d]
            if dates and len(set(dates)) == 1:
                picking.date_backdating = dates[0]
            else:
                picking.date_backdating = False

    def _action_done(self):
        # 1) Capture la date d'effet AVANT super
        backdate_map = {}
        for picking in self:
            dates = [d for d in picking.move_line_ids.mapped('date_backdating') if d]
            if dates:
                backdate_map[picking.id] = max(dates)

        # 2) Validation standard
        result = super()._action_done()

        if not backdate_map:
            return result

        # 3) Forcer la date partout APRES super
        for picking_id, backdate in backdate_map.items():
            picking = self.env['stock.picking'].browse(picking_id)
            done_moves = picking.move_ids.filtered(lambda m: m.state == 'done')

            # 3a) stock.move.date
            if done_moves:
                done_moves.write({'date': backdate})
            # 3b) stock.move.line.date
            move_lines = done_moves.move_line_ids
            if move_lines:
                move_lines.write({'date': backdate})
            # 3c) picking.date_done
            picking.write({'date_done': backdate})

            # 3d) stock.valuation.layer.create_date
            if 'stock.valuation.layer' in self.env.registry.models and done_moves:
                layers = self.env['stock.valuation.layer'].search([
                    ('stock_move_id', 'in', done_moves.ids),
                ])
                if layers:
                    self.env.cr.execute(
                        "UPDATE stock_valuation_layer SET create_date = %s WHERE id IN %s",
                        (backdate, tuple(layers.ids)),
                    )
                # 3e) account.move.date pour les ecritures en brouillon
                am_ids = layers.mapped('account_move_id').ids
                if am_ids:
                    backdate_d = backdate.date()
                    self.env['account.move'].browse(am_ids).filtered(
                        lambda m: m.state == 'draft'
                    ).write({'date': backdate_d})

        return result
