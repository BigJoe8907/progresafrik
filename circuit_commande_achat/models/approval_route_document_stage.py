# -*- coding: utf-8 -*-
from odoo import _, api, models
from odoo.exceptions import AccessError


class ApprovalRouteDocumentStage(models.Model):
    """Les étapes générées sur une commande ouverte à tous les utilisateurs
    internes par le moteur d'origine : pour une commande du circuit, seul le
    module (en sudo) les crée, les tranche ou les efface."""
    _inherit = 'approval.route.document.stage'

    def _circuit_protected(self, targets):
        order_ids = [res_id for res_model, res_id in targets
                     if res_model == 'purchase.order' and res_id]
        if not order_ids:
            return False
        orders = self.env['purchase.order'].sudo().browse(order_ids).exists()
        return bool(orders.filtered('circuit_enabled'))

    def _circuit_guard(self, targets):
        if not self.env.su and self._circuit_protected(targets):
            raise AccessError(_(
                "Les étapes du circuit de validation ne se modifient pas "
                "manuellement."))

    @api.model_create_multi
    def create(self, vals_list):
        self._circuit_guard(
            [(vals.get('res_model'), vals.get('res_id')) for vals in vals_list])
        return super().create(vals_list)

    def write(self, vals):
        targets = [(s.res_model, s.res_id) for s in self.sudo()]
        if 'res_model' in vals or 'res_id' in vals:
            targets += [(vals.get('res_model', s.res_model),
                         vals.get('res_id', s.res_id)) for s in self.sudo()]
        self._circuit_guard(targets)
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_circuit(self):
        self._circuit_guard([(s.res_model, s.res_id) for s in self.sudo()])
