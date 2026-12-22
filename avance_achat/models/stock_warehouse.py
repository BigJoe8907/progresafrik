# -*- coding: utf-8 -*-
from odoo import fields, models


class StockWarehouse(models.Model):
    _inherit = 'stock.warehouse'

    avance_destination_partner_id = fields.Many2one(
        'res.partner', string="Destination des achats directs",
        domain="[('is_delivery_destination', '=', True)]",
        help="Service ou point de vente porte sur les demandes d'avance "
             "generees depuis le reapprovisionnement de cet entrepot. Si ce "
             "champ est vide, la destination portant le meme nom que "
             "l'entrepot est retenue automatiquement.")

    def _avance_destination(self):
        """Destination a porter sur une demande d'avance issue de cet
        entrepot : la correspondance explicite si elle existe, sinon celle
        qui porte le meme nom."""
        self.ensure_one()
        if self.avance_destination_partner_id:
            return self.avance_destination_partner_id
        name = (self.name or '').strip()
        Partner = self.env['res.partner']
        if not name:
            return Partner
        return Partner.search([
            ('is_delivery_destination', '=', True),
            ('name', '=ilike', name),
        ], limit=1)
