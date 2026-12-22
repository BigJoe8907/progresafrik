# -*- coding: utf-8 -*-
from datetime import datetime, time
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class StockInventoryReportWizard(models.TransientModel):
    _name = 'stock.inventory.report.wizard'
    _description = "Générer un rapport d'inventaire par date"

    inventory_date = fields.Selection(
        selection='_get_inventory_dates',
        string="Date d'inventaire", required=True,
        help="Dates auxquelles des ajustements d'inventaire ont été appliqués.",
    )
    location_id = fields.Many2one(
        'stock.location', string='Emplacement (optionnel)',
        domain="[('usage', '=', 'internal')]",
        help="Limiter à un emplacement. Vide = tous les emplacements.",
    )
    excluded_category_ids = fields.Many2many(
        'product.category', string="Catégories à exclure",
        help="Les articles de ces catégories ne seront pas affichés sur le "
             "rapport imprimé.",
    )

    @api.model
    def _get_inventory_dates(self):
        """Dates distinctes des ajustements d'inventaire appliqués."""
        mls = self.env['stock.move.line'].search([
            ('move_id.is_inventory', '=', True),
            ('state', '=', 'done'),
            ('product_id.is_storable', '=', True),
        ])
        days = sorted({ml.date.date() for ml in mls if ml.date}, reverse=True)
        return [(d.strftime('%Y-%m-%d'), d.strftime('%d/%m/%Y')) for d in days]

    def action_generate(self):
        self.ensure_one()
        day = fields.Date.from_string(self.inventory_date)
        day_start = datetime.combine(day, time.min)
        day_end = datetime.combine(day, time.max)

        domain = [
            ('move_id.is_inventory', '=', True),
            ('state', '=', 'done'),
            ('product_id.is_storable', '=', True),
            ('date', '>=', day_start),
            ('date', '<=', day_end),
        ]
        move_lines = self.env['stock.move.line'].search(domain)
        if not move_lines:
            raise UserError(_("Aucun ajustement d'inventaire trouvé à cette date."))

        # Agréger l'écart par (article, emplacement réel) avec son signe.
        ecarts = {}
        for ml in move_lines:
            if ml.location_dest_id.usage == 'internal':      # gain
                loc, ecart = ml.location_dest_id, ml.quantity
            elif ml.location_id.usage == 'internal':         # perte
                loc, ecart = ml.location_id, -ml.quantity
            else:
                continue
            if self.location_id and loc.id != self.location_id.id:
                continue
            key = (ml.product_id.id, loc.id)
            ecarts[key] = ecarts.get(key, 0.0) + ecart

        if not ecarts:
            raise UserError(_("Aucun mouvement d'inventaire exploitable à cette date."))

        lines = []
        for (product_id, location_id), ecart in ecarts.items():
            product = self.env['product.product'].browse(product_id)
            # Quantité comptée = stock à la fin de la journée d'inventaire
            # (inclut l'ajustement) ; théorique = compté − écart.
            counted = product.with_context(
                to_date=day_end, location=location_id).qty_available
            theoretical = counted - ecart
            lines.append((0, 0, {
                'product_id': product_id,
                'location_id': location_id,
                'product_uom_id': product.uom_id.id,
                'theoretical_qty': theoretical,
                'counted_qty': counted,
                'unit_cost': product.standard_price or 0.0,
            }))

        report = self.env['stock.inventory.report'].create({
            'date': day_start,
            'note': _("Reconstitué depuis les ajustements appliqués le %s "
                      "(écart exact ; théorique/compté reconstitués).")
                    % day.strftime('%d/%m/%Y'),
            'excluded_category_ids': [(6, 0, self.excluded_category_ids.ids)],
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
