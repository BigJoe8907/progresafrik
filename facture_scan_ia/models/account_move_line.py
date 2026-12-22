# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    # Imputation proposee par le scan IA, comparee a celle de la facture
    # validee pour apprendre des corrections du comptable.
    scan_ia_compte_propose_id = fields.Many2one(
        'account.account', string="Compte propose par le scan IA",
        copy=False, readonly=True)
    scan_ia_taxe_proposee_ids = fields.Many2many(
        'account.tax', 'account_move_line_scan_ia_taxe_rel', 'line_id', 'tax_id',
        string="Taxes proposees par le scan IA", copy=False, readonly=True)
