# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    pos_acompte_account_id = fields.Many2one(
        related='company_id.pos_acompte_account_id', readonly=False)
    pos_acompte_journal_id = fields.Many2one(
        related='company_id.pos_acompte_journal_id', readonly=False)

    def action_setup_pos_acompte(self):
        self.ensure_one()
        return self.company_id.action_setup_pos_acompte()
