# -*- coding: utf-8 -*-
from odoo import _, fields, models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    stock_request_id = fields.Many2one('stock.request',
        string="Demande de stock", readonly=True, copy=False, index=True)

    def _action_done(self):
        res = super()._action_done()
        for picking in self:
            request = picking.stock_request_id.sudo()
            if request and request.state == 'verified':
                request.state = 'done'
                request.message_post(body=_(
                    "Livraison %(p)s effectuee : demande livree.", p=picking.name))
        return res

    def stock_request_reverse_forced(self, origin=None):
        """Contre-transfert (retour) d'une livraison VALIDEE : reprend chaque
        mouvement en sens inverse (source <-> destination), quantites forcees
        meme si le stock devient negatif. Renvoie le picking de retour."""
        self.ensure_one()
        if self.state != 'done':
            return False
        now = fields.Datetime.now()
        moves = []
        for move in self.move_ids.filtered(lambda m: m.state == 'done'):
            qty = move.quantity
            if qty <= 0:
                continue
            moves.append((0, 0, {
                'product_id': move.product_id.id,
                'product_uom_qty': qty,
                'product_uom': move.product_uom.id,
                'location_id': move.location_dest_id.id,
                'location_dest_id': move.location_id.id,
                'company_id': self.company_id.id,
                'date': now,
            }))
        if not moves:
            return False
        ret = self.env['stock.picking'].create({
            'picking_type_id': self.picking_type_id.id,
            'location_id': self.location_dest_id.id,
            'location_dest_id': self.location_id.id,
            'origin': _("Annulation %s", origin or self.origin or self.name),
            'scheduled_date': now,
            'company_id': self.company_id.id,
            'move_ids': moves,
        })
        ret.action_confirm()
        for m in ret.move_ids:
            m.quantity = m.product_uom_qty
            m.picked = True
        ret.with_context(
            skip_backorder=True, cancel_backorder=True)._action_done()
        return ret
