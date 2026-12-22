# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    non_conforming = fields.Boolean(string="Reception non conforme",
        copy=False, tracking=True)
    non_conformity_reason = fields.Text(string="Motif de non-conformite", copy=False)

    def action_flag_non_conforming(self):
        self.ensure_one()
        if self.picking_type_id.code != 'incoming':
            raise UserError(_("Action reservee aux receptions fournisseurs."))
        if not self.non_conformity_reason:
            raise UserError(_("Veuillez renseigner le motif de la non-conformite."))
        self.non_conforming = True
        Alert = self.env['purchase.alert'].sudo()
        Alert.create({
            'alert_type': 'reception_non_conforming',
            'severity': 'critical',
            'description': _(
                "Reception signalee non conforme :\n"
                "Bon de livraison : %(p)s\nFournisseur : %(s)s\n"
                "Bon de commande : %(po)s\nMotif : %(r)s",
                p=self.name, s=self.partner_id.display_name or '',
                po=self.purchase_id.name or '-', r=self.non_conformity_reason),
            'picking_id': self.id,
            'partner_id': self.partner_id.id or False,
            'purchase_order_id': self.purchase_id.id or False,
            'company_id': self.company_id.id,
        })
        self.message_post(body=_(
            "Reception signalee non conforme.\nMotif : %s") % self.non_conformity_reason)
