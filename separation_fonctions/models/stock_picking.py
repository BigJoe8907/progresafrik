# -*- coding: utf-8 -*-
from odoo import _, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def button_validate(self):
        """Empeche l'acheteur (ou createur du BC) de valider la reception
        fournisseur du meme BC. Acheteur != Receptionnaire."""
        current_uid = self.env.user.id
        is_acheteur = self.env.user.has_group(
            'separation_fonctions.group_sf_acheteur')
        for picking in self:
            if not picking.company_id.sf_enabled:
                continue
            if picking.picking_type_id.code != 'incoming':
                continue
            # Role Acheteur : ne valide JAMAIS une reception fournisseur.
            if is_acheteur:
                raise UserError(_(
                    "⛔ Separation des fonctions\n\n"
                    "Regle : Acheteur ≠ Receptionnaire\n\n"
                    "Votre role est « Acheteur » : vous ne pouvez pas "
                    "valider une reception fournisseur. La reception doit "
                    "etre validee par le receptionnaire."))
            po = picking.purchase_id
            if not po:
                continue
            buyer_ids = set()
            if po.user_id:
                buyer_ids.add(po.user_id.id)
            if po.create_uid:
                buyer_ids.add(po.create_uid.id)
            if current_uid in buyer_ids:
                raise UserError(_(
                    "⛔ Separation des fonctions\n\n"
                    "Bon de commande : %(po)s\n"
                    "Regle : Acheteur ≠ Receptionnaire\n\n"
                    "Vous ne pouvez pas valider la reception car vous etes "
                    "l'acheteur ou le createur de ce bon de commande. "
                    "La reception doit etre realisee par une autre personne.",
                    po=po.name,
                ))
        return super().button_validate()
