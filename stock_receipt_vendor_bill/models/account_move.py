from odoo import api, fields, models

from .stock_picking import BILL_RELATION


class AccountMove(models.Model):
    _inherit = "account.move"

    receipt_picking_ids = fields.Many2many(
        comodel_name="stock.picking",
        relation=BILL_RELATION,
        column1="move_id",
        column2="picking_id",
        string="Receipts",
        copy=False,
        readonly=True,
        help="Inventory receipts this bill was created from.",
    )
    receipt_picking_count = fields.Integer(
        string="Number of Receipts",
        compute="_compute_receipt_picking_count",
    )

    @api.depends("receipt_picking_ids")
    def _compute_receipt_picking_count(self):
        for move in self:
            move.receipt_picking_count = len(move.receipt_picking_ids)

    def action_view_receipt_pickings(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id(
            "stock.action_picking_tree_all"
        )
        pickings = self.receipt_picking_ids
        action["context"] = {"create": False}
        if len(pickings) == 1:
            action["views"] = [(self.env.ref("stock.view_picking_form").id, "form")]
            action["res_id"] = pickings.id
        else:
            action["domain"] = [("id", "in", pickings.ids)]
        return action
