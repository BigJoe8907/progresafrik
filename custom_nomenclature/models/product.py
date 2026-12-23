from odoo import models, fields, api

class ProductTemplate(models.Model):
    _inherit = 'product.template'

    nomenclature_ids = fields.Many2many(
        'nomenclature.nomenclature',
        string='Nomenclatures',
        help="Nomenclatures auxquelles ce produit est rattaché"
    )

    # Option : afficher un taux principal (le premier, ou le plus élevé, etc.)
    main_nomenclature_rate = fields.Float(
        string='Taux principal (%)',
        compute='_compute_main_rate',
        store=True
    )

    @api.depends('nomenclature_ids.rate')
    def _compute_main_rate(self):
        for product in self:
            if product.nomenclature_ids:
                # Par exemple : on prend le taux le plus élevé
                product.main_nomenclature_rate = max(product.nomenclature_ids.mapped('rate'))
            else:
                product.main_nomenclature_rate = 0.0