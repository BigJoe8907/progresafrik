from odoo import models, fields, api

class SaleOrder(models.Model):
    _inherit = 'sale.order'

    has_assigned_pickings = fields.Boolean(
        string="Has Assigned Pickings",
        compute='_compute_has_assigned_pickings',
        store=False,
    )
    has_done_pickings = fields.Boolean(
        string="Has Done Pickings",
        compute='_compute_has_done_pickings',
        store=False,
    )
    has_posted_invoices = fields.Boolean(
        string="Has Posted Invoices",
        compute='_compute_has_posted_invoices',
        store=False,
    )

    has_payable_invoices = fields.Boolean(
        string="Has Payable Invoices",
        compute='_compute_has_payable_invoices',
        store=False,
    )

    @api.depends('invoice_ids', 'invoice_ids.state', 'invoice_ids.payment_state', 'invoice_ids.move_type')
    def _compute_has_payable_invoices(self):
        for order in self:
            order.has_payable_invoices = any(
                invoice.state == 'posted' and
                invoice.payment_state in ('not_paid', 'partial', 'in_payment') and
                invoice.move_type in ('out_invoice', 'out_refund', 'in_invoice', 'in_refund', 'out_receipt', 'in_receipt')
                for invoice in order.invoice_ids
            )

    def action_register_payment(self):
        """Ouvre l'assistant de paiement pour la première facture éligible."""
        self.ensure_one()
        invoice = self.invoice_ids.filtered(
            lambda inv: inv.state == 'posted' and
                        inv.payment_state in ('not_paid', 'partial', 'in_payment') and
                        inv.move_type in ('out_invoice', 'out_refund', 'in_invoice', 'in_refund', 'out_receipt', 'in_receipt')
        )[:1]
        if invoice:
            return invoice.action_register_payment()
        return False

    def _compute_has_assigned_pickings(self):
        for order in self:
            # Vérifier si picking_ids existe, sinon utiliser une recherche
            try:
                pickings = order.picking_ids
                order.has_assigned_pickings = any(picking.state == 'assigned' for picking in pickings)
            except AttributeError:
                pickings = self.env['stock.picking'].search([
                    ('sale_id', '=', order.id),
                    ('state', '=', 'assigned'),
                ])
                order.has_assigned_pickings = bool(pickings)

    def _compute_has_done_pickings(self):
        for order in self:
            # Vérifier si picking_ids existe, sinon utiliser une recherche
            try:
                pickings = order.picking_ids
                order.has_done_pickings = any(picking.state == 'done' for picking in pickings)
            except AttributeError:
                pickings = self.env['stock.picking'].search([
                    ('sale_id', '=', order.id),
                    ('state', '=', 'done'),
                ])
                order.has_done_pickings = bool(pickings)

    @api.depends('invoice_ids', 'invoice_ids.state', 'invoice_ids.move_type')
    def _compute_has_posted_invoices(self):
        for order in self:
            order.has_posted_invoices = any(
                invoice.state == 'posted' and
                invoice.move_type in ('out_invoice', 'out_refund', 'in_invoice', 'in_refund', 'out_receipt', 'in_receipt')
                for invoice in order.invoice_ids
            )

    def action_print_picking(self):
        """Appelle l'action d'impression pour les transferts à l'état 'assigned'."""
        self.ensure_one()
        try:
            pickings = self.picking_ids.filtered(lambda p: p.state == 'assigned')
        except AttributeError:
            pickings = self.env['stock.picking'].search([
                ('sale_id', '=', self.id),
                ('state', '=', 'assigned'),
            ], limit=1)
        if pickings:
            return pickings[0].do_print_picking()
        return False

    def action_print_picking_report(self):
        """Appelle l'action de rapport pour les transferts à l'état 'done'."""
        self.ensure_one()
        try:
            pickings = self.picking_ids.filtered(lambda p: p.state == 'done')
        except AttributeError:
            pickings = self.env['stock.picking'].search([
                ('sale_id', '=', self.id),
                ('state', '=', 'done'),
            ], limit=1)
        if pickings:
            return self.env.ref('stock.action_report_picking').report_action(pickings)
        return False

    def action_print_invoice(self):
        """Appelle l'action d'impression pour les factures postées."""
        self.ensure_one()
        invoices = self.invoice_ids.filtered(
            lambda inv: inv.state == 'posted' and
                        inv.move_type in ('out_invoice', 'out_refund', 'in_invoice', 'in_refund', 'out_receipt', 'in_receipt')
        )
        if invoices:
            return invoices[0].action_print_pdf()
        return False