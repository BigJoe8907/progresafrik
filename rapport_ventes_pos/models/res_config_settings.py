# -*- coding: utf-8 -*-
from odoo import models, fields, api

class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # unified_report_recruit_ids = fields.Many2many(
    #     related='company_id.unified_report_recruit_ids', 
    #     readonly=False,
    #     string="Destinataires du Rapport Ventes & POS"
    # )
    # unified_report_frequency = fields.Selection(
    #     related='company_id.unified_report_frequency',
    #     readonly=False,
    #     string="Fréquence d'envoi"
    # )

    def set_values(self):
        super(ResConfigSettings, self).set_values()
        # Update logic for cron could go here if we wanted to dynamically change cron interval,
        # but for now we'll just store the preference and handle the logic in the cron execution.
