# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AccountPaymentRegister(models.TransientModel):
    _inherit = 'account.payment.register'

    sf_over_needed = fields.Boolean(
        compute='_compute_sf_over_needed', string="Seuil espèces dépassé")

    @api.depends('amount', 'journal_id', 'payment_date', 'payment_type',
                 'partner_type', 'company_id')
    def _compute_sf_over_needed(self):
        for wizard in self:
            wizard.sf_over_needed = bool(
                wizard.payment_type == 'outbound'
                and wizard.partner_type == 'supplier'
                and wizard.company_id
                and wizard.company_id.sf_cash_violation_message(
                    wizard.journal_id, wizard.amount or 0.0,
                    wizard.payment_date))

    def action_sf_over_submit(self):
        """Depuis l'assistant « Payer » : crée le paiement en BROUILLON
        (sans le valider), le soumet au circuit de dépassement de seuil
        (double approbation) et l'ouvre. Les factures d'origine sont
        mémorisées pour être lettrées automatiquement à la validation."""
        self.ensure_one()
        if not self.sf_over_needed:
            raise UserError(_("Ce paiement ne dépasse aucun seuil : "
                              "validez-le normalement."))
        invoices = self.line_ids.mapped('move_id')
        payment = self.env['account.payment'].create({
            'payment_type': self.payment_type,
            'partner_type': self.partner_type,
            'partner_id': self.partner_id.id,
            'amount': self.amount,
            'currency_id': self.currency_id.id,
            'date': self.payment_date,
            'journal_id': self.journal_id.id,
            'payment_method_line_id': self.payment_method_line_id.id,
            'memo': self.communication,
            'company_id': self.company_id.id,
            'sf_over_invoice_ids': [(6, 0, invoices.ids)],
        })
        payment.action_sf_over_submit()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Paiement (dépassement soumis)"),
            'res_model': 'account.payment',
            'res_id': payment.id,
            'view_mode': 'form',
            'target': 'current',
        }
