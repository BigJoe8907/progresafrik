# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    last_purchase_price = fields.Float(
        string="Dernier prix d'achat", compute='_compute_purchase_price_stats',
        digits='Product Price')
    last_purchase_date = fields.Date(
        string="Date du dernier achat", compute='_compute_purchase_price_stats')
    last_purchase_partner_id = fields.Many2one(
        'res.partner', string="Dernier fournisseur",
        compute='_compute_purchase_price_stats')
    avg_purchase_price = fields.Float(
        string="Prix d'achat moyen", compute='_compute_purchase_price_stats',
        digits='Product Price',
        help="Prix moyen pondere par les quantites sur la periode de "
             "reference (12 mois par defaut).")
    purchase_price_variation = fields.Float(
        string="Variation du prix (%)",
        compute='_compute_purchase_price_stats',
        help="Ecart entre le dernier prix paye et le prix moyen de la "
             "periode. Une variation inhabituelle doit etre expliquee.")
    purchase_supplier_count = fields.Integer(
        string="Fournisseurs sur la periode",
        compute='_compute_purchase_price_stats')

    @api.model
    def _price_history_months(self):
        return int(self.env['ir.config_parameter'].sudo().get_param(
            'revue_achats.price_history_months', 12))

    def _compute_purchase_price_stats(self):
        History = self.env['purchase.price.history'].sudo()
        cutoff = fields.Date.context_today(self) - relativedelta(
            months=self._price_history_months())
        for template in self:
            rows = History.search([
                ('product_tmpl_id', '=', template.id),
                ('date', '>=', cutoff),
            ], order='date desc')
            if not rows:
                template.last_purchase_price = 0.0
                template.last_purchase_date = False
                template.last_purchase_partner_id = False
                template.avg_purchase_price = 0.0
                template.purchase_price_variation = 0.0
                template.purchase_supplier_count = 0
                continue
            last = rows[0]
            qty = sum(rows.mapped('quantity'))
            amount = sum(rows.mapped('amount_total'))
            average = amount / qty if qty else 0.0
            template.last_purchase_price = last.price_unit
            template.last_purchase_date = last.date
            template.last_purchase_partner_id = last.partner_id
            template.avg_purchase_price = average
            template.purchase_price_variation = (
                (last.price_unit - average) / average * 100 if average else 0.0)
            template.purchase_supplier_count = len(set(rows.mapped('partner_id').ids))

    def action_view_price_history(self):
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id(
            'revue_achats.action_purchase_price_history')
        action['domain'] = [('product_tmpl_id', '=', self.id)]
        action['name'] = _("Historique des prix - %s", self.display_name)
        return action


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def action_view_price_history(self):
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id(
            'revue_achats.action_purchase_price_history')
        action['domain'] = [('product_id', '=', self.id)]
        action['name'] = _("Historique des prix - %s", self.display_name)
        return action
