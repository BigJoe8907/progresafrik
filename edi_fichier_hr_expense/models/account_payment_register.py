# -*- coding: utf-8 -*-
from odoo import models


class AccountPaymentRegister(models.TransientModel):
    _inherit = 'account.payment.register'

    def _aib_pending_expenses(self):
        """Notes de frais à AIB en attente parmi les pièces du paiement
        courant : on trouve les sheets dont un des moves est en train
        d'être réglé, puis on filtre les expenses qui ont une taxe AIB
        au paiement non encore traitée."""
        self.ensure_one()
        if not self.line_ids:
            return self.env['hr.expense']
        move_ids = self.line_ids.move_id.ids
        sheets = self.env['hr.expense.sheet'].search([
            ('account_move_ids', 'in', move_ids),
        ])
        return sheets.expense_line_ids.filtered(
            lambda e: e.apply_aib_withholding
                      and e.aib_payment_tax_id
                      and not e.aib_payment_processed)

    def _aib_payment_context(self):
        """Enrichit le contexte AIB du paiement avec les notes de frais
        éligibles. On laisse les factures fournisseurs au super() ;
        les dépenses arrivent ici en source additionnelle."""
        ctx = super()._aib_payment_context()
        expenses = self._aib_pending_expenses()
        if expenses:
            ctx['sources_extra'] = list(ctx['sources_extra']) + list(expenses)
            ctx['total_amount'] += sum(e.aib_payment_amount for e in expenses)
            ctx['accounts'] = set(ctx['accounts']) | {
                e.aib_payment_tax_id.aib_payable_account_id
                for e in expenses if e.aib_payment_tax_id
            }
            ctx['accounts'].discard(False)
            ctx['accounts'].discard(self.env['account.account'])
        return ctx
