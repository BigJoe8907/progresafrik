# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    purchase_last_date = fields.Date(
        string="Dernier achat", compute='_compute_purchase_stats',
        search='_search_purchase_last_date')
    purchase_amount_period = fields.Monetary(
        string="Achats sur la periode", compute='_compute_purchase_stats',
        currency_field='currency_id')
    purchase_line_count_period = fields.Integer(
        string="Lignes d'achat sur la periode",
        compute='_compute_purchase_stats')

    @api.model
    def _purchase_review_months(self):
        return int(self.env['ir.config_parameter'].sudo().get_param(
            'revue_achats.review_months', 12))

    def _compute_purchase_stats(self):
        History = self.env['purchase.price.history'].sudo()
        cutoff = fields.Date.context_today(self) - relativedelta(
            months=self._purchase_review_months())
        for partner in self:
            commercial = partner.commercial_partner_id
            rows = History.search([('partner_id', '=', commercial.id)],
                                  order='date desc')
            partner.purchase_last_date = rows[0].date if rows else False
            recent = rows.filtered(lambda r: r.date and r.date >= cutoff)
            partner.purchase_amount_period = sum(recent.mapped('amount_total'))
            partner.purchase_line_count_period = len(recent)

    def _search_purchase_last_date(self, operator, value):
        """Permet de filtrer sur la date du dernier achat (fournisseurs
        inactifs notamment)."""
        self.env.cr.execute("""
            SELECT partner_id, MAX(date) AS last_date
            FROM purchase_price_history
            WHERE partner_id IS NOT NULL
            GROUP BY partner_id
        """)
        rows = self.env.cr.fetchall()
        matching = []
        for partner_id, last_date in rows:
            if self._compare_date(last_date, operator, value):
                matching.append(partner_id)
        if operator in ('=', '<=', '<') and not value:
            # « Jamais achete » : fournisseurs absents de l'historique.
            with_history = [r[0] for r in rows]
            never = self.search([('supplier_rank', '>', 0),
                                 ('id', 'not in', with_history)])
            matching += never.ids
        return [('id', 'in', matching)]

    @api.model
    def _compare_date(self, left, operator, right):
        if left is None or right in (False, None):
            return False
        if isinstance(right, str):
            right = fields.Date.to_date(right)
        comparisons = {
            '=': lambda a, b: a == b,
            '!=': lambda a, b: a != b,
            '<': lambda a, b: a < b,
            '<=': lambda a, b: a <= b,
            '>': lambda a, b: a > b,
            '>=': lambda a, b: a >= b,
        }
        compare = comparisons.get(operator)
        return compare(left, right) if compare else False

    def action_view_supplier_price_history(self):
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id(
            'revue_achats.action_purchase_price_history')
        action['domain'] = [('partner_id', '=', self.commercial_partner_id.id)]
        action['name'] = _("Achats - %s", self.display_name)
        return action
