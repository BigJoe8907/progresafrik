# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

VENDOR_MOVE_TYPES = ('in_invoice', 'in_refund')


class AccountMove(models.Model):
    _inherit = 'account.move'

    partner_supplier_validation_state = fields.Selection(
        related='partner_id.commercial_partner_id.supplier_validation_state',
        string="Etat validation fournisseur",
    )
    supplier_validation_enabled = fields.Boolean(
        related='company_id.supplier_validation_enabled')

    @api.constrains('partner_id', 'move_type', 'company_id')
    def _check_supplier_validated(self):
        for move in self:
            if move.move_type not in VENDOR_MOVE_TYPES:
                continue
            if not move.company_id.supplier_validation_enabled:
                continue
            partner = move.partner_id.commercial_partner_id
            if partner and partner.supplier_validation_state != 'validated':
                raise ValidationError(_(
                    "⛔ Fournisseur non valide\n\n"
                    "Fournisseur : %(partner)s\n"
                    "Etat actuel : %(state)s\n\n"
                    "Ce fournisseur ne peut pas etre utilise sur une facture.",
                    partner=partner.display_name,
                    state=dict(partner._fields['supplier_validation_state'].selection).get(
                        partner.supplier_validation_state, partner.supplier_validation_state),
                ))

    def _post(self, soft=True):
        for move in self.filtered(
                lambda m: m.move_type in VENDOR_MOVE_TYPES
                and m.company_id.supplier_validation_enabled):
            partner = move.partner_id.commercial_partner_id
            if partner and partner.supplier_validation_state != 'validated':
                raise UserError(_(
                    "⛔ Comptabilisation impossible\n\n"
                    "Piece : %(move)s\n"
                    "Fournisseur : %(partner)s\n\n"
                    "Le fournisseur doit etre valide par un Directeur avant facturation.",
                    move=move.name or move.display_name, partner=partner.display_name,
                ))
        return super()._post(soft=soft)
