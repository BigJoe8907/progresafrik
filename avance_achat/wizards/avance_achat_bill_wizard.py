# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AvanceAchatBillWizard(models.TransientModel):
    _name = 'avance.achat.bill.wizard'
    _description = "Chargement d'une facture fournisseur"

    avance_id = fields.Many2one('avance.achat', string="Demande",
                                required=True)
    available_partner_ids = fields.Many2many(
        'res.partner', string="Fournisseurs a facturer",
        compute='_compute_available_partners')
    partner_id = fields.Many2one(
        'res.partner', string="Fournisseur", required=True,
        domain="[('id', 'in', available_partner_ids)]",
        help="Seuls apparaissent les fournisseurs ayant des quantites "
             "recues qui restent a facturer sur cette demande.")
    line_count = fields.Integer(string="Lignes a charger",
                                compute='_compute_preview')
    amount_total = fields.Monetary(string="Montant", compute='_compute_preview',
                                   currency_field='currency_id')
    currency_id = fields.Many2one(
        'res.currency', related='avance_id.currency_id', readonly=True)

    @api.depends('avance_id')
    def _compute_available_partners(self):
        for wizard in self:
            by_partner = wizard.avance_id._remaining_by_partner() \
                if wizard.avance_id else {}
            wizard.available_partner_ids = [
                (6, 0, [p.id for p in by_partner])]

    @api.depends('avance_id', 'partner_id')
    def _compute_preview(self):
        for wizard in self:
            entries = []
            if wizard.avance_id and wizard.partner_id:
                entries = wizard.avance_id._remaining_by_partner().get(
                    wizard.partner_id, [])
            wizard.line_count = len(entries)
            wizard.amount_total = sum(
                qty * line.price_unit for line, qty in entries)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        avance = self.env['avance.achat'].browse(
            values.get('avance_id') or self.env.context.get('default_avance_id'))
        if avance:
            partners = list(avance._remaining_by_partner())
            # Un seul fournisseur concerne : autant le proposer d'emblee.
            if len(partners) == 1:
                values['partner_id'] = partners[0].id
        return values

    def action_load_bill(self):
        self.ensure_one()
        if not self.partner_id:
            raise UserError(_("Choisissez le fournisseur a facturer."))
        return self.avance_id._create_bill_for_partner(self.partner_id)
