from odoo import models, fields, api


class Nomenclature(models.Model):
    _name = 'nomenclature.nomenclature'
    _description = 'Nomenclature Douanière / Fiscale'
    _order = 'code, name'

    name = fields.Char(string="Description", required=True)
    code = fields.Char(string="Code SH", required=True, help="Ex: 8504.40.90")
    rate = fields.Float(string="Taux (%)", required=True, default=5.0,
                        digits=(5, 2), help="Ex: 5.00, 10.00, 20.00")

    product_ids = fields.Many2many(
        'product.template',
        string='Produits associés',
        help="Produits rattachés à cette nomenclature"
    )
    product_count = fields.Integer(string="Nb produits", compute='_compute_product_count')

    @api.depends('product_ids')
    def _compute_product_count(self):
        for rec in self:
            rec.product_count = len(rec.product_ids)

    # ← MÉTHODE OBLIGATOIRE POUR LE BOUTON
    def action_view_products(self):
        self.ensure_one()
        return {
            'name': f'Produits - {self.code}',
            'type': 'ir.actions.act_window',
            'res_model': 'product.template',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.product_ids.ids)],
            'context': {
                'default_nomenclature_ids': [(6, 0, self.ids)]
            },
        }