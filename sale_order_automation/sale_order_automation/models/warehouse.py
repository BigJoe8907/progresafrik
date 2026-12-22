from odoo import api, fields, models


class StockWarehouse(models.Model):
    _inherit = "stock.warehouse"

    is_delivery_set_to_done = fields.Boolean(string="Is Delivery Set to Done")
    create_invoice=fields.Boolean(string='Create Invoice?')
    validate_invoice = fields.Boolean(string='Validate invoice?')

    normalize_invoices = fields.Boolean(string='Normalize Invoices?')



    def action_normalize_invoices(self):
        sale_orders = self.env["sale.order"].search([("warehouse_id", "=", self.id)])
        invoices = self.env["account.move"].search([("invoice_origin", "in", sale_orders.mapped("name")), ("move_type", "=", "out_invoice")])
        for invoice in invoices:
            invoice.normaliser_facture()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Normalisation des factures',
                'message': 'Les factures associées à cet entrepôt ont été soumises à la normalisation.',
                'type': 'success',
                'sticky': False,
            }
        }

