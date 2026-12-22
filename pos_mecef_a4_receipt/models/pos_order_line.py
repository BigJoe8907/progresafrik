from odoo import api, fields, models

class PosOrderLine(models.Model):
    _inherit = 'pos.order.line'

    discount_amount = fields.Float(
        string='Montant Remise',
        compute='_compute_discount_amount',
        store=False,
        digits='Product Price'
    )

    @api.depends('price_unit', 'discount', 'qty')
    def _compute_discount_amount(self):
        for line in self:
            if line.discount and line.price_unit and line.qty:
                # Calcul du montant de la remise : (prix unitaire * pourcentage de remise) * quantité
                discount_per_unit = line.price_unit * (line.discount / 100.0)
                line.discount_amount = discount_per_unit * line.qty
            else:
                line.discount_amount = 0.0