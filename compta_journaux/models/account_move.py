from odoo import models

class AccountMove(models.Model):
    _inherit = "account.move"

    def _get_suitable_journal_ids(self, move_type, company):
        journals = self.env['account.journal'].search([
            ('company_id', '=', company.id)
        ])
        return journals.ids
