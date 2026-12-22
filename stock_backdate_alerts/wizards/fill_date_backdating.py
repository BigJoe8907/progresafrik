# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError, AccessError

from ..models.stock_move_line import check_backdate


class FillDateBackdating(models.TransientModel):
    _name = 'fill.date.backdating'
    _description = "Remplir la date d'effet sur les operations"

    date_backdating = fields.Datetime(
        string="Date d'effet",
        required=True,
        default=fields.Datetime.now,
    )

    @api.constrains('date_backdating')
    def _check_date(self):
        try:
            check_backdate(self.date_backdating)
        except UserError as ue:
            raise ValidationError(ue.args[0]) from ue

    def action_apply(self):
        self.ensure_one()
        if not self.env.user.has_group(
            'stock_backdate_alerts.group_stock_backdate'
        ):
            raise AccessError(_(
                "Vous n'avez pas le droit d'antidater des operations de stock. "
                "Contactez votre administrateur (groupe 'Stock / Antidatage')."
            ))
        picking_id = self.env.context.get('active_id')
        if not picking_id:
            return {'type': 'ir.actions.act_window_close'}
        picking = self.env['stock.picking'].browse(picking_id)
        if picking.move_line_ids:
            picking.move_line_ids.write({
                'date_backdating': self.date_backdating,
            })
        return {'type': 'ir.actions.act_window_close'}
