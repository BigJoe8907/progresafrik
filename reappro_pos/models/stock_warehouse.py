# -*- coding: utf-8 -*-
from odoo import fields, models


class StockWarehouse(models.Model):
    _inherit = 'stock.warehouse'

    reappro_source = fields.Selection([
        ('company', "Reglage de la societe"),
        ('pos', "Ventes au point de vente"),
        ('stock', "Mouvements de stock sortants"),
        ('consumption', "Consommation en production"),
    ], string="Source de la demande", default='company',
        help="Comment se mesure la demande dans cet entrepot. Une superette "
             "se pilote sur la caisse, un magasin de matieres premieres sur "
             "la consommation. Laisser « Reglage de la societe » pour "
             "suivre le parametrage general.")
    reappro_categ_ids = fields.Many2many(
        'product.category', 'reappro_wh_categ_incl_rel',
        'warehouse_id', 'categ_id',
        string="Categories analysees",
        help="Si renseigne, seules ces categories sont analysees dans cet "
             "entrepot, sous-categories comprises. Laisser vide pour "
             "analyser tout ce qui n'est pas exclu.")
    reappro_excluded_categ_ids = fields.Many2many(
        'product.category', 'reappro_wh_categ_excl_rel',
        'warehouse_id', 'categ_id',
        string="Categories exclues",
        help="S'ajoute aux categories exclues au niveau de la societe.")

    def _reappro_source(self):
        """Source retenue pour cet entrepot, avec repli sur la societe."""
        self.ensure_one()
        if self.reappro_source and self.reappro_source != 'company':
            return self.reappro_source
        return self.company_id.reappro_source or 'pos'
