# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    stock_request_default_warehouse_id = fields.Many2one(
        'stock.warehouse', string="Entrepôt émetteur par défaut",
        help="Entrepôt qui envoie par défaut lors d'une demande de stock. "
             "Il pré-remplit le champ « Entrepôt » de chaque nouvelle "
             "demande (modifiable au cas par cas).")
    stock_request_follower_ids = fields.Many2many(
        'res.partner', 'stock_request_company_follower_rel',
        'company_id', 'partner_id',
        string="Abonnés auto des demandes de stock",
        help="Contacts ajoutés automatiquement comme abonnés de CHAQUE "
             "demande de stock (à la soumission, à la vérification et à la "
             "réception validée/refusée). Ils reçoivent ainsi les "
             "notifications du fil de discussion.")
