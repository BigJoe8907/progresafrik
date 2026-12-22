# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import _, api, fields, models


class MargeComputeWizard(models.TransientModel):
    _name = 'marge.compute.wizard'
    _description = "Lancer l'analyse des marges"

    company_id = fields.Many2one(
        'res.company', string="Societe", required=True,
        default=lambda self: self.env.company)
    date_from = fields.Date(string="Debut de periode", required=True)
    date_to = fields.Date(string="Fin de periode", required=True)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        company = self.env['res.company'].browse(
            values.get('company_id')) or self.env.company
        today = fields.Date.context_today(self)
        values.setdefault('date_to', today)
        values.setdefault(
            'date_from', today - timedelta(days=max(company.marge_period_days, 7)))
        return values

    @api.onchange('company_id')
    def _onchange_company_id(self):
        if not self.company_id:
            return
        today = fields.Date.context_today(self)
        self.date_to = today
        self.date_from = today - timedelta(
            days=max(self.company_id.marge_period_days, 7))

    def action_compute(self):
        self.ensure_one()
        results = self.env['marge.analysis'].with_company(
            self.company_id).run_analysis(
                self.company_id, self.date_from, self.date_to)
        action = self.env['ir.actions.actions']._for_xml_id(
            'marge_produits.action_marge_analysis')
        action['domain'] = [('id', 'in', results.ids)]
        return action
