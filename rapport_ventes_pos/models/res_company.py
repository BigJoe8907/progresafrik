# -*- coding: utf-8 -*-
from odoo import models, fields
from odoo.exceptions import UserError

class ResCompany(models.Model):
    _inherit = 'res.company'

    unified_report_emails = fields.Char(string='Emails des Destinataires', help='Séparez les emails par des virgules')
    
    # Independent Frequency Toggles
    report_daily_enabled = fields.Boolean(string='Rapport Quotidien', default=True)
    report_weekly_enabled = fields.Boolean(string='Rapport Hebdomadaire', default=True)
    report_monthly_enabled = fields.Boolean(string='Rapport Mensuel', default=True)
    
    def action_send_report_now(self):
        """Manually trigger the report sending for today."""
        self.ensure_one()
        if not self.unified_report_emails:
            raise UserError("Veuillez d'abord configurer les emails des destinataires.")
        
        # Trigger manual daily report for today
        self.env['sale.pos.unified.report'].with_company(self)._cron_send_report(force=True)
