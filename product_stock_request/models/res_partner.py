# -*- coding: utf-8 -*-
from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    is_delivery_destination = fields.Boolean(
        string="Destination de demande de stock",
        help="Coche pour les contacts destinataires des demandes de stock "
             "(BOULANGERIE, PATISSERIE, SNACKING, BOUTIQUE, MAGASIN).",
    )
