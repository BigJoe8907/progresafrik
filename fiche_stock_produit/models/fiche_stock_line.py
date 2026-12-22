# -*- coding: utf-8 -*-
"""Lignes de la fiche de stock (résultat du rapport, non persistant)."""
from odoo import fields, models

LINE_TYPES = [
    ('initial', "Stock initial"),
    ('move', "Mouvement"),
    ('final', "Stock final"),
]


class FicheStockLine(models.TransientModel):
    _name = 'fiche.stock.line'
    _description = "Ligne de fiche de stock"
    _order = 'product_id, sequence, date, id'

    wizard_id = fields.Many2one('fiche.stock.wizard', required=True,
                                ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    line_type = fields.Selection(LINE_TYPES, string="Type", required=True,
                                 default='move')
    product_id = fields.Many2one('product.product', string="Produit",
                                 required=True, index=True)
    product_uom_id = fields.Many2one('uom.uom', string="Unité")
    date = fields.Datetime(string="Date")
    origin = fields.Char(
        string="Référence origine",
        help="Document à l'origine de l'opération : bon de commande "
             "fournisseur, commande client, caisse et ticket du point de "
             "vente, ajustement d'inventaire…")
    reference = fields.Char(
        string="Référence mouvement",
        help="Transfert, rebut ou ajustement ayant réalisé le mouvement.")
    partner_id = fields.Many2one('res.partner', string="Partenaire")
    location_id = fields.Many2one(
        'stock.location', string="Emplacement",
        help="Emplacement de stock concerné : celui où le produit est entré "
             "(entrée) ou d'où il est sorti (sortie).")
    lot_id = fields.Many2one('stock.lot', string="Lot / N° série")
    qty_in = fields.Float(string="Entrée", digits='Product Unit of Measure')
    qty_out = fields.Float(string="Sortie", digits='Product Unit of Measure')
    balance = fields.Float(string="Stock restant",
                           digits='Product Unit of Measure',
                           help="Quantité détenue dans le périmètre après ce "
                                "mouvement.")
    company_id = fields.Many2one('res.company', string="Société")
