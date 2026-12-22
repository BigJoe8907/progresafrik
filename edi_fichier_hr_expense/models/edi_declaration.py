# -*- coding: utf-8 -*-
from odoo import models


class EdiDeclaration(models.Model):
    _inherit = 'edi.declaration'

    def _collect_aib_extra_lines(self, current_seq):
        """Ajoute les notes de frais avec retenue AIB comptabilisée
        dans la période. La date de rattachement à la déclaration est
        ``aib_payment_date`` (= date du remboursement de la dépense).

        Le « vrai fournisseur » de la dépense (vendor_id) est utilisé
        comme tiers de la ligne EDI, pas l'employé."""
        vals_list = super()._collect_aib_extra_lines(current_seq)
        self.ensure_one()
        if not self.date_from or not self.date_to:
            return vals_list

        expenses = self.env['hr.expense'].search([
            ('company_id', '=', self.company_id.id),
            ('state', 'in', ('done', 'approved', 'reported')),
            ('aib_payment_processed', '=', True),
            ('aib_payment_date', '>=', self.date_from),
            ('aib_payment_date', '<=', self.date_to),
        ], order='aib_payment_date, id')

        for exp in expenses:
            tax = exp.aib_payment_tax_id
            if not tax:
                continue
            base = exp.untaxed_amount_currency or 0.0
            tax_amount = exp.aib_payment_amount
            if not base and not tax_amount:
                continue
            rate = abs(tax.amount)
            vendor = exp.vendor_id or exp.partner_id
            # On rattache la ligne au mouvement du paiement (write-off)
            # si on l'a, sinon au move comptable de la sheet, sinon
            # vide.
            move = exp.aib_payment_entry_id or (
                exp.sheet_id.account_move_ids[:1]
                if exp.sheet_id and exp.sheet_id.account_move_ids
                else self.env['account.move'])

            vals = {
                'move_id': move.id if move else False,
                'partner_id': vendor.id if vendor else False,
                'ifu': (vendor.vat or '') if vendor else '',
                'partner_name': vendor.display_name if vendor
                                else (exp.name or ''),
                'invoice_number': (exp.reference or exp.name or '')[:60],
                'invoice_date': exp.date,
                'direction': 'purchase',
                'base_amount': base,
                'edi_nature': tax.edi_nature or False,
                'taux_aib': self._rate_to_taux(rate),
            }
            vals_list.append(vals)
        return vals_list
