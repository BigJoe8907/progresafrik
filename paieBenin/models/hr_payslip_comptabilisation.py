# -*- coding: utf-8 -*-
"""Écriture de paie comptabilisée dès la validation du bulletin.

Odoo crée l'écriture de chaque bulletin en brouillon : elle attend que le
service comptable la comptabilise. Quand la société le choisit, elle l'est
au moment même où le bulletin est validé.
"""
from odoo import models


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    def _action_create_account_move(self):
        # Odoo comptabilise aussi les autres bulletins des lots concernés : on
        # retient ce qui existait avant pour ne toucher qu'aux écritures créées
        # ici, jamais à un brouillon laissé de côté exprès.
        bulletins = self | self.payslip_run_id.slip_ids
        avant = bulletins.move_id
        res = super()._action_create_account_move()
        nouvelles = (bulletins.move_id - avant).filtered(
            lambda move: move.state == 'draft' and move.company_id.bj_post_payroll_moves)
        if nouvelles:
            # Créées en sudo par Odoo : l'agent de paie n'a pas forcément les
            # droits comptables, et l'écriture suit la décision de la société.
            nouvelles.sudo().action_post()
        return res
