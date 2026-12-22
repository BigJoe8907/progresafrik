# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    partner_supplier_validation_state = fields.Selection(
        related='partner_id.commercial_partner_id.supplier_validation_state',
        string="Etat validation fournisseur",
    )
    supplier_validation_enabled = fields.Boolean(
        related='company_id.supplier_validation_enabled')

    @api.constrains('partner_id', 'company_id')
    def _check_supplier_validated(self):
        for order in self:
            if not order.company_id.supplier_validation_enabled:
                continue
            partner = order.partner_id.commercial_partner_id
            if partner and partner.supplier_validation_state != 'validated':
                raise ValidationError(_(
                    "⛔ Fournisseur non valide\n\n"
                    "Fournisseur : %(partner)s\n"
                    "Etat actuel : %(state)s\n\n"
                    "Ce fournisseur ne peut pas etre utilise sur un bon "
                    "de commande tant qu'un Directeur ne l'a pas valide.",
                    partner=partner.display_name,
                    state=dict(partner._fields['supplier_validation_state'].selection).get(
                        partner.supplier_validation_state, partner.supplier_validation_state),
                ))

    def button_confirm(self):
        for order in self.filtered(
                lambda o: o.company_id.supplier_validation_enabled):
            partner = order.partner_id.commercial_partner_id
            if partner and partner.supplier_validation_state != 'validated':
                state_label = dict(
                    partner._fields['supplier_validation_state'].selection
                ).get(partner.supplier_validation_state, partner.supplier_validation_state)
                raise UserError(_(
                    "⛔ Confirmation impossible\n\n"
                    "Bon de commande : %(order)s\n"
                    "Fournisseur : %(partner)s\n"
                    "Etat actuel : %(state)s\n\n"
                    "Le fournisseur doit etre valide par un Directeur avant tout achat.",
                    order=order.name or order.display_name,
                    partner=partner.display_name, state=state_label,
                ))
        return super().button_confirm()
