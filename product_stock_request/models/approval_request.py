# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

PRODUCT_REQUEST_CATEGORY = 'product_stock_request.approval_category_product_request'
RESPONSIBLE_GROUP = 'product_stock_request.group_product_request_responsible'
PRODUCT_REQUEST_ACTIVITY_SUMMARY = "Demande de produit a traiter"


class ApprovalRequest(models.Model):
    _inherit = 'approval.request'

    is_product_request = fields.Boolean(string="Demande de produit",
        compute='_compute_is_product_request', store=True)
    product_designation = fields.Char(string="Designation")
    product_uom_id = fields.Many2one('uom.uom', string="Unite de mesure")
    product_characteristic = fields.Text(string="Caracteristique / Description")
    created_product_tmpl_id = fields.Many2one('product.template',
        string="Produit cree", readonly=True, copy=False)

    @api.depends('category_id')
    def _compute_is_product_request(self):
        category = self.env.ref(PRODUCT_REQUEST_CATEGORY, raise_if_not_found=False)
        for request in self:
            request.is_product_request = bool(category) \
                and request.category_id.id == (category.id if category else 0)

    def _notify_product_responsibles(self):
        self.ensure_one()
        group = self.env.ref(RESPONSIBLE_GROUP, raise_if_not_found=False)
        if not group:
            return
        for user in group.user_ids:
            self.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=PRODUCT_REQUEST_ACTIVITY_SUMMARY,
                note=_("La demande de produit « %(name)s » a ete soumise.",
                       name=self.product_designation or self.name or ''))

    def _close_product_request_activities(self, feedback=None):
        for request in self:
            activities = request.activity_ids.filtered(
                lambda a: a.summary == PRODUCT_REQUEST_ACTIVITY_SUMMARY)
            if not activities:
                continue
            if feedback:
                activities.sudo().action_feedback(feedback=feedback)
            else:
                activities.sudo().unlink()

    def action_confirm(self):
        res = super().action_confirm()
        for request in self:
            if request.is_product_request:
                request._notify_product_responsibles()
        return res

    def action_refuse(self):
        res = super().action_refuse()
        for request in self:
            if request.is_product_request:
                request._close_product_request_activities()
        return res

    def action_cancel(self):
        res = super().action_cancel()
        for request in self:
            if request.is_product_request:
                request._close_product_request_activities()
        return res

    def action_create_product(self):
        self.ensure_one()
        if not self.is_product_request:
            raise UserError(_("Cette demande n'est pas une demande de produit."))
        if not self.env.user.has_group(RESPONSIBLE_GROUP):
            raise UserError(_("Action reservee au Responsable Achat et Creation Produit."))
        if self.request_status != 'approved':
            raise UserError(_("La demande doit etre approuvee."))
        if self.created_product_tmpl_id:
            raise UserError(_("Le produit a deja ete cree."))
        if not self.product_designation or not self.product_uom_id:
            raise UserError(_("Renseignez la designation et l'unite de mesure."))
        product = self.env['product.template'].sudo().create({
            'name': self.product_designation,
            'uom_id': self.product_uom_id.id,
            'type': 'consu',
            'is_storable': True,
            'purchase_ok': True,
            'sale_ok': True,
            'description': self.product_characteristic or False,
        })
        self.sudo().write({'created_product_tmpl_id': product.id})
        self.message_post(body=_("Produit « %(name)s » cree.", name=product.display_name))
        self._close_product_request_activities(feedback=_("Produit cree."))
        return self.action_view_created_product()

    def action_view_created_product(self):
        self.ensure_one()
        if not self.created_product_tmpl_id:
            return False
        return {
            'type': 'ir.actions.act_window', 'name': _("Produit cree"),
            'res_model': 'product.template', 'res_id': self.created_product_tmpl_id.id,
            'view_mode': 'form', 'target': 'current',
        }
