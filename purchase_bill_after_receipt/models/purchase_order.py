# -*- coding: utf-8 -*-
from odoo import _, models
from odoo.exceptions import UserError


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    def action_create_invoice(self, *args, **kwargs):
        for order in self:
            # receipt_status vide = rien à recevoir (services) -> autorisé
            if order.receipt_status in ('pending', 'partial'):
                raise UserError(_(
                    "Bon de commande %(po)s : la facture fournisseur ne peut "
                    "être créée qu'une fois la réception TOTALE effectuée.",
                    po=order.name))
        return super().action_create_invoice(*args, **kwargs)
