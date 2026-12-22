from odoo import api, models, fields

class ProductComboPosExtension(models.Model):
    _inherit = 'product.combo'

    items_total = fields.Float(string='Items Total', compute='_compute_items_total', store=False)
    total_price = fields.Float(string='Total Price', compute='_compute_total_price', store=False)

    @api.depends('combo_item_ids.extra_price')
    def _compute_items_total(self):
        for combo in self:
            combo.items_total = sum(combo.combo_item_ids.mapped('extra_price')) if combo.combo_item_ids else 0.0

    @api.depends('items_total', 'base_price')
    def _compute_total_price(self):
        for combo in self:
            combo.total_price = (combo.base_price or 0.0) + (combo.items_total or 0.0)

    @api.model
    def _load_pos_data_fields(self, config):
        fields = super(ProductComboPosExtension, self)._load_pos_data_fields(config)
        for f in ('items_total', 'total_price'):
            if f not in fields:
                fields.append(f)
        return fields
