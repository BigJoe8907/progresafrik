from odoo import models, fields, api

class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    montant_ttc = fields.Monetary(
        string='Montant TTC',
        compute='_compute_montant_ttc',
        store=True,
        readonly=True,
        currency_field='currency_id',
        help="Montant total TTC (Quantité * Prix unitaire)"
    )

    @api.depends('quantity', 'price_unit')
    def _compute_montant_ttc(self):
        for line in self:
            line.montant_ttc = line.quantity * line.price_unit

class AccountMove(models.Model):
    _inherit = 'account.move'

    total_montant_ttc = fields.Monetary(
        string='Total Montant TTC',
        compute='_compute_total_montant_ttc',
        store=True,
        readonly=True,
        currency_field='currency_id',
        help="Somme des Montants TTC des lignes de facture"
    )

    @api.depends('invoice_line_ids.montant_ttc')
    def _compute_total_montant_ttc(self):
        for move in self:
            move.total_montant_ttc = sum(line.montant_ttc for line in move.invoice_line_ids)
