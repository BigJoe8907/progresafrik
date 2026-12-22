# -*- coding: utf-8 -*-
from odoo import models, fields, api


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    alert_qty = fields.Float(
        string="Stock d'alerte",
        digits='Product Unit of Measure',
        help="Seuil d'alerte specifique a ce produit. Une alerte est generee "
             "quand la quantite disponible passe sous ce seuil. Ce champ est "
             "independant des regles d'approvisionnement min/max (orderpoints).",
        default=0.0,
    )
    alert_active = fields.Boolean(
        string='Activer les alertes',
        default=False,
        help="Si coche, le produit sera surveille par le cron d'alertes de stock.",
    )
    alert_responsible_ids = fields.Many2many(
        'res.users',
        'product_template_alert_user_rel',
        'product_tmpl_id', 'user_id',
        string='Responsables stock',
        help="Utilisateurs qui recevront l'email d'alerte et l'activite. "
             "Si vide, les membres du groupe 'Stock / Manager' sont utilises.",
    )

    def _get_alert_recipients(self):
        self.ensure_one()
        if self.alert_responsible_ids:
            return self.alert_responsible_ids
        managers = self.env.ref('stock.group_stock_manager', raise_if_not_found=False)
        return managers.users if managers else self.env['res.users']
