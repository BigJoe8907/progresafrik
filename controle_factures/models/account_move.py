# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = 'account.move'

    reception_missing = fields.Boolean(
        string="Reception manquante",
        compute='_compute_reception_missing',
        help="Vrai si la facture fournisseur est rattachee a au moins un "
             "bon de commande qui attend encore une reception validee.",
    )

    @api.depends('invoice_line_ids.purchase_line_id.order_id.picking_ids.state',
                 'move_type')
    def _compute_reception_missing(self):
        for move in self:
            move.reception_missing = False
            if move.move_type not in ('in_invoice', 'in_refund'):
                continue
            pos = move.invoice_line_ids.mapped('purchase_line_id.order_id')
            if not pos:
                continue
            for po in pos:
                if not po.picking_ids:
                    continue
                if not po.picking_ids.filtered(lambda p: p.state == 'done'):
                    move.reception_missing = True
                    break

    def _post(self, soft=True):
        """Empeche la comptabilisation d'une facture fournisseur sans
        reception validee correspondante."""
        for move in self.filtered(
                lambda m: m.move_type in ('in_invoice', 'in_refund')):
            move._check_reception_done()
        return super()._post(soft=soft)

    def _check_reception_done(self):
        """Verifie qu'au moins une reception est validee pour chaque BC
        rattache, si ce BC contient des produits physiques."""
        self.ensure_one()
        purchase_orders = self.invoice_line_ids.mapped(
            'purchase_line_id.order_id')
        if not purchase_orders:
            return
        missing = []
        for po in purchase_orders:
            if not po.picking_ids:
                continue
            done = po.picking_ids.filtered(lambda p: p.state == 'done')
            if not done:
                missing.append(po)
        if missing:
            raise UserError(_(
                "Comptabilisation impossible.\n\n"
                "Aucune reception validee n'est rattachee aux bons de "
                "commande suivants :\n%(pos)s\n\n"
                "Une facture fournisseur ne peut etre comptabilisee sans "
                "rapprochement avec une reception correspondante. "
                "Veuillez d'abord faire valider la reception par le "
                "magasinier.",
                pos="\n".join("- %s" % po.name for po in missing),
            ))
