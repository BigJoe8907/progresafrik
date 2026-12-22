# -*- coding: utf-8 -*-
from odoo import models


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
        posted._copy_origin_attachments()
        return posted

    def _get_origin_attachment_records(self):
        """Documents d'origine dont les pièces jointes doivent remonter sur
        l'écriture : bons de commande d'achat, de vente, et notes de frais.
        Retourne une liste de recordsets."""
        self.ensure_one()
        AML = self.env['account.move.line']
        lines = self.invoice_line_ids
        records = []

        # Bon de commande d'achat -> facture fournisseur
        if 'purchase_line_id' in AML._fields:
            orders = lines.purchase_line_id.order_id
            if orders:
                records.append(orders)

        # Bon de commande de vente -> facture client
        if 'sale_line_ids' in AML._fields:
            orders = lines.sale_line_ids.order_id
            if orders:
                records.append(orders)

        # Note de frais -> écriture (le reçu est porté par la dépense)
        if 'hr.expense' in self.env:
            Expense = self.env['hr.expense']
            if 'account_move_id' in Expense._fields:
                expenses = Expense.search([('account_move_id', '=', self.id)])
                if expenses:
                    records.append(expenses)
                    if 'sheet_id' in Expense._fields and expenses.sheet_id:
                        records.append(expenses.sheet_id)

        return records

    def _copy_origin_attachments(self):
        """Copie sur chaque écriture les PJ (hors champs binaires) de ses
        documents d'origine, sans doublon (par empreinte / nom)."""
        Attachment = self.env['ir.attachment'].sudo()
        for move in self:
            sources = move._get_origin_attachment_records()
            if not sources:
                continue
            # PJ déjà présentes sur la pièce (anti-doublon)
            existing = Attachment.search([
                ('res_model', '=', 'account.move'),
                ('res_id', '=', move.id),
                ('res_field', '=', False),
            ])
            seen = {att.checksum or att.name for att in existing}
            for rec in sources:
                source_atts = Attachment.search([
                    ('res_model', '=', rec._name),
                    ('res_id', 'in', rec.ids),
                    ('res_field', '=', False),
                ])
                for att in source_atts:
                    key = att.checksum or att.name
                    if key in seen:
                        continue
                    seen.add(key)
                    att.copy({
                        'res_model': 'account.move',
                        'res_id': move.id,
                        'name': att.name,
                    })
