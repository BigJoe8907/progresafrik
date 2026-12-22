from odoo import models, _, api, fields
from odoo.exceptions import UserError
import logging

_logger = logging.getLogger(__name__)


class ApprovalRequestBypass(models.Model):
    _inherit = 'approval.request'

    purchase_order_ids = fields.One2many('purchase.order', 'approval_request_id', string='Purchase Orders')
    purchase_order_count = fields.Integer(string='Purchase Orders', compute='_compute_purchase_order_count', store=True)

    @api.depends('purchase_order_ids')
    def _compute_purchase_order_count(self):
        for rec in self:
            rec.purchase_order_count = len(rec.purchase_order_ids)

    def action_create_purchase_orders(self):
        try:
            return super(ApprovalRequestBypass, self).action_create_purchase_orders()
        except UserError as e:
            msg = str(e or '')
            lowered = msg.lower()
            if 'fournisseur' in lowered or 'vendor' in lowered or 'supplier' in lowered:
                _logger.warning('Intercepted vendor selection UserError while creating RFQs: %s', msg)
                # Try to open the Purchase Order form so the user can inspect/create RFQs manually.
                try:
                    view = self.env.ref('purchase.purchase_order_form')

                    # Try to collect product lines from the approval.request using common field names.
                    order_lines = []
                    for record in (self if len(self) > 1 else self):
                        candidate_attrs = ('line_ids', 'product_line_ids', 'request_line_ids', 'request_lines', 'approval_line_ids', 'product_request_line_ids')
                        for attr in candidate_attrs:
                            if hasattr(record, attr):
                                lines = getattr(record, attr)
                                for l in lines:
                                    try:
                                        pid = getattr(l, 'product_id', False)
                                        if not pid:
                                            continue
                                        pid = pid.id if hasattr(pid, 'id') else pid
                                        qty = (getattr(l, 'product_qty', None) or getattr(l, 'quantity', None) or getattr(l, 'qty', None) or getattr(l, 'qty_requested', None) or getattr(l, 'amount', None)) or 1.0
                                        uom = getattr(l, 'product_uom_id', False)
                                        uom_id = uom.id if uom and hasattr(uom, 'id') else False
                                        order_line_vals = {
                                            'product_id': pid,
                                            'product_qty': qty,
                                        }
                                        if uom_id:
                                            order_line_vals['product_uom_id'] = uom_id
                                        order_lines.append((0, 0, order_line_vals))
                                    except Exception:
                                        continue
                                # stop after first matching attribute
                                if order_lines:
                                    break
                        if order_lines:
                            break

                    ctx = dict(self.env.context or {})

                    # If the approval request contains a vendor/partner, set it as default on the PO.
                    vendor = False
                    for fld in ('vendor_id', 'partner_id', 'supplier_id', 'vendor'):
                        if hasattr(record, fld):
                            vendor = getattr(record, fld)
                            break
                    if vendor:
                        vendor_id = vendor.id if hasattr(vendor, 'id') else vendor
                        ctx.update({'default_partner_id': vendor_id})

                    if order_lines:
                        ctx.update({'default_order_line': order_lines})

                    # If opening for a single approval request, link new POs to it
                    if len(self) == 1:
                        try:
                            ctx.update({'default_approval_request_id': self.id})
                        except Exception:
                            pass

                    return {
                        'type': 'ir.actions.act_window',
                        'name': _('Purchase Order'),
                        'res_model': 'purchase.order',
                        'view_mode': 'form',
                        'view_id': view.id,
                        'target': 'current',
                        'context': ctx,
                    }
                except Exception:
                    # Fallback: display a notification if the view cannot be opened
                    return {
                        'type': 'ir.actions.client',
                        'tag': 'display_notification',
                        'params': {
                            'title': _('RFQ Creation Bypassed'),
                            'message': _("La création des demandes de prix a été contournée — certaines lignes n'ont pas de fournisseur. Ouvrez les commandes d'achat manuellement."),
                            'type': 'warning',
                            'sticky': True,
                        }
                    }
            # re-raise other UserErrors
            raise

    def action_open_purchase_orders(self):
        """Open purchase orders related to suppliers found on the approval request's product lines.

        The method tries multiple likely locations for product lines on the request and
        collects supplier partners from `product.supplierinfo` (seller entries). If no
        suppliers are found, it will fallback to any `vendor_id`/`partner_id` on the request.
        """
        self.ensure_one()
        product_ids = []
        candidate_attrs = ('line_ids', 'product_line_ids', 'request_line_ids', 'request_lines', 'approval_line_ids', 'product_request_line_ids')
        for attr in candidate_attrs:
            if hasattr(self, attr):
                lines = getattr(self, attr)
                for l in lines:
                    pid = getattr(l, 'product_id', False)
                    if pid:
                        product_ids.append(pid.id if hasattr(pid, 'id') else pid)
                if product_ids:
                    break

        # also check direct product_id field
        if not product_ids and hasattr(self, 'product_id') and getattr(self, 'product_id'):
            p = getattr(self, 'product_id')
            product_ids = [p.id if hasattr(p, 'id') else p]

        supplier_partner_ids = []
        if product_ids:
            products = self.env['product.product'].browse(product_ids)
            for product in products:
                sellers = product.seller_ids
                for s in sellers:
                    if s.partner_id:
                        supplier_partner_ids.append(s.partner_id.id)

        # fallback to vendor/partner on the request
        if not supplier_partner_ids:
            for fld in ('vendor_id', 'partner_id', 'supplier_id', 'vendor'):
                if hasattr(self, fld) and getattr(self, fld):
                    vendor = getattr(self, fld)
                    supplier_partner_ids = [vendor.id if hasattr(vendor, 'id') else vendor]
                    break

        domain = []
        if supplier_partner_ids:
            domain.append(('partner_id', 'in', list(set(supplier_partner_ids))))
        if product_ids:
            domain.append(('order_line.product_id', 'in', list(set(product_ids))))

        return {
            'type': 'ir.actions.act_window',
            'name': 'Purchase Orders',
            'res_model': 'purchase.order',
            'view_mode': 'list,form',
            'domain': domain or [],
            'context': dict(self.env.context or {}),
        }


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    approval_request_id = fields.Many2one('approval.request', string='Approval Request', copy=False)
