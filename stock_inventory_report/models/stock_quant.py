# -*- coding: utf-8 -*-
from odoo import models, _
from odoo.exceptions import UserError


class StockQuant(models.Model):
    _inherit = 'stock.quant'

    def action_create_inventory_report(self):
        """Fige les quants sélectionnés (théorique / compté / écart) dans un
        enregistrement réimprimable, puis l'ouvre.

        Appelée depuis l'action « Rapport d'inventaire » sur la vue des
        Ajustements d'inventaire.  Les valeurs sont copiées telles qu'au
        moment de l'appel, donc le rapport reste valable même après avoir
        « Appliqué » l'ajustement (qui remet la quantité comptée à zéro).
        """
        quants = self.filtered(lambda q: q.product_id and q.product_id.is_storable)
        if not quants:
            raise UserError(_("Aucun produit stockable à inventorier dans la "
                              "sélection."))

        lines = []
        for q in quants:
            cost = q.product_id.standard_price or 0.0
            lines.append((0, 0, {
                'product_id': q.product_id.id,
                'location_id': q.location_id.id,
                'lot_id': q.lot_id.id,
                'product_uom_id': q.product_id.uom_id.id,
                'theoretical_qty': q.quantity,
                # quantité comptée : ce qui a été saisi (0 si non compté)
                'counted_qty': q.inventory_quantity,
                'unit_cost': cost,
            }))

        report = self.env['stock.inventory.report'].create({
            'line_ids': lines,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _("Rapport d'inventaire"),
            'res_model': 'stock.inventory.report',
            'res_id': report.id,
            'view_mode': 'form',
            'target': 'current',
        }
