# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class AibManualProcessWizard(models.TransientModel):
    """Comptabilisation manuelle d'une retenue à la source par OD, pour
    une facture dont le paiement a été enregistré séparément.

    Permet de choisir la taxe retenue concernée (une facture peut en
    porter plusieurs), le montant (par défaut tout le restant de cette
    taxe) et la date de l'OD, qui détermine le mois de déclaration EDI.
    """
    _name = 'aib.manual.process.wizard'
    _description = "Comptabilisation manuelle d'une retenue à la source"

    invoice_id = fields.Many2one(
        'account.move', string="Facture", required=True, readonly=True,
        ondelete='cascade')
    partner_id = fields.Many2one(
        related='invoice_id.partner_id', string="Tiers", readonly=True)
    allowed_tax_ids = fields.Many2many(
        related='invoice_id.withholding_tax_ids')
    aib_tax_id = fields.Many2one(
        'account.tax', string="Taxe retenue", required=True,
        domain="[('id', 'in', allowed_tax_ids)]")
    currency_id = fields.Many2one(
        related='invoice_id.currency_id', readonly=True)
    aib_total_amount = fields.Monetary(
        string="Retenue totale (cette taxe)",
        compute='_compute_tax_amounts', currency_field='currency_id')
    aib_remaining_amount = fields.Monetary(
        string="Restant à prélever (cette taxe)",
        compute='_compute_tax_amounts', currency_field='currency_id')
    aib_amount = fields.Monetary(
        string="Montant à retenir", required=True,
        currency_field='currency_id',
        help="Par défaut, tout le restant de la taxe choisie. Saisissez un "
             "montant inférieur si le paiement enregistré à part n'était "
             "que partiel : la base HT correspondante est calculée au "
             "prorata et le solde restera à prélever.")
    aib_date = fields.Date(
        string="Date de la retenue", required=True,
        default=fields.Date.context_today,
        help="Date portée sur l'OD de retenue ; elle détermine le mois de "
             "la déclaration EDI. Par défaut, la date du dernier paiement "
             "rapproché avec la facture.")

    @api.depends('invoice_id', 'aib_tax_id')
    def _compute_tax_amounts(self):
        for wiz in self:
            if wiz.invoice_id and wiz.aib_tax_id:
                wiz.aib_total_amount = wiz.invoice_id._aib_tax_total(
                    wiz.aib_tax_id)
                wiz.aib_remaining_amount = wiz.invoice_id._aib_tax_remaining(
                    wiz.aib_tax_id)[0]
            else:
                wiz.aib_total_amount = wiz.aib_remaining_amount = 0.0

    @api.onchange('aib_tax_id')
    def _onchange_aib_tax_id(self):
        for wiz in self:
            if wiz.invoice_id and wiz.aib_tax_id:
                wiz.aib_amount = wiz.invoice_id._aib_tax_remaining(
                    wiz.aib_tax_id)[0]

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        invoice_id = self.env.context.get('default_invoice_id') \
            or res.get('invoice_id')
        if invoice_id:
            invoice = self.env['account.move'].browse(invoice_id)
            tax = invoice._aib_first_pending_tax()
            if 'aib_tax_id' in fields_list and tax:
                res['aib_tax_id'] = tax.id
            if 'aib_amount' in fields_list and tax:
                res['aib_amount'] = invoice._aib_tax_remaining(tax)[0]
            if 'aib_date' in fields_list:
                payment_date = invoice._get_last_reconciled_payment_date()
                if payment_date:
                    res['aib_date'] = payment_date
        return res

    def action_confirm(self):
        self.ensure_one()
        return self.invoice_id._process_aib_payment_manual(
            aib_date=self.aib_date, amount=self.aib_amount,
            tax=self.aib_tax_id)
