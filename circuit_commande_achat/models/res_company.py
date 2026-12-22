# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ResCompany(models.Model):
    _inherit = 'res.company'

    circuit_achat_enabled = fields.Boolean(
        string="Circuit des commandes fournisseurs", default=False,
        help="Si coché, toute commande fournisseur de CETTE société suit le "
             "circuit préparation → contrôle → approbation avant d'être "
             "confirmée, et les garde-fous des achats directs "
             "s'appliquent. Si décoché, le module est sans effet.")
    circuit_achat_route_id = fields.Many2one(
        'approval.route', string="Circuit appliqué aux commandes",
        domain="[('model', '=', 'purchase.order')]",
        help="Circuit d'approbation appliqué d'office à chaque commande "
             "soumise. Ses étapes s'enchaînent dans l'ordre : toutes les "
             "étapes sauf la dernière sont des contrôles, la dernière est "
             "l'approbation qui confirme la commande.")

    @api.constrains('circuit_achat_enabled')
    def _check_circuit_achat_pending(self):
        for company in self.filtered(lambda c: not c.circuit_achat_enabled):
            pending = self.env['purchase.order'].sudo().search([
                ('company_id', '=', company.id),
                ('state', '=', 'to approve'),
                ('circuit_submit_uid', '!=', False),
            ], limit=5)
            if pending:
                raise ValidationError(_(
                    "Des commandes attendent une décision du circuit "
                    "(%(orders)s) : faites-les approuver, renvoyer ou retirer "
                    "avant de désactiver le circuit de %(company)s.",
                    orders=", ".join(pending.mapped('name')),
                    company=company.display_name))

    @api.constrains('circuit_achat_route_id')
    def _check_circuit_achat_route(self):
        for company in self:
            route = company.circuit_achat_route_id
            if route and route.model != 'purchase.order':
                raise ValidationError(_(
                    "Le circuit « %s » ne s'applique pas aux commandes "
                    "fournisseurs.", route.display_name))
            if route and route.company_id != company:
                raise ValidationError(_(
                    "Le circuit « %(route)s » appartient à la société "
                    "%(other)s : choisissez un circuit de %(company)s.",
                    route=route.display_name,
                    other=route.company_id.display_name,
                    company=company.display_name))
