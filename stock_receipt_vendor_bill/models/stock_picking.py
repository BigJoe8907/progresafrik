import os

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

BILL_RELATION = "stock_picking_vendor_bill_rel"


class StockPicking(models.Model):
    _inherit = "stock.picking"

    vendor_bill_ids = fields.Many2many(
        comodel_name="account.move",
        relation=BILL_RELATION,
        column1="picking_id",
        column2="move_id",
        string="Vendor Bills",
        copy=False,
        readonly=True,
    )
    vendor_bill_count = fields.Integer(
        string="Number of Vendor Bills",
        compute="_compute_vendor_bill_count",
    )
    vendor_invoice_ids = fields.Many2many(
        comodel_name="ir.attachment",
        relation="stock_picking_vendor_invoice_rel",
        column1="picking_id",
        column2="attachment_id",
        string="Vendor Invoice",
        copy=False,
        help="Invoice document received from the vendor. A copy is attached to "
             "the bill created from this receipt.",
    )
    billing_state = fields.Selection(
        selection=[
            ("not_billable", "Not billable"),
            ("to_bill", "To bill"),
            ("billed", "Billed"),
        ],
        string="Billing Status",
        compute="_compute_billing_state",
        store=True,
        help="Receipts encoded directly in Inventory can be billed from here. "
             "Receipts linked to a purchase order keep the standard purchase "
             "billing flow and are reported as not billable.",
    )

    @api.depends("vendor_bill_ids")
    def _compute_vendor_bill_count(self):
        for picking in self:
            picking.vendor_bill_count = len(picking.vendor_bill_ids)

    @api.depends("state", "picking_type_code", "vendor_bill_ids.state")
    def _compute_billing_state(self):
        for picking in self:
            if not picking._is_directly_billable():
                picking.billing_state = "not_billable"
            elif picking._get_open_vendor_bills():
                picking.billing_state = "billed"
            else:
                picking.billing_state = "to_bill"

    def _is_directly_billable(self):
        """A receipt can be billed here only when accounting has no other source
        for it: it is a validated incoming transfer without a purchase order."""
        self.ensure_one()
        if self.picking_type_code != "incoming" or self.state != "done":
            return False
        if "purchase_id" in self._fields and self.purchase_id:
            return False
        return True

    def _get_open_vendor_bills(self):
        return self.vendor_bill_ids.filtered(lambda move: move.state != "cancel")

    def _validate_billable_selection(self):
        """Keep only the receipts that can be billed here, refusing a selection
        that cannot end up on a single vendor bill.

        Called both by the button and by the wizard, because the wizard is also
        reachable from the Actions menu of any transfer list.
        """
        pickings = self.filtered(lambda picking: picking._is_directly_billable())
        if not pickings:
            raise UserError(_(
                "A vendor bill can only be created from a validated receipt that "
                "is not linked to a purchase order."
            ))
        billed = pickings.filtered(lambda picking: picking._get_open_vendor_bills())
        if billed:
            raise UserError(_(
                "The following receipts already have a vendor bill:\n%s",
                "\n".join(billed.mapped("name")),
            ))
        if len(pickings.company_id) > 1:
            raise UserError(_("The selected receipts must belong to the same company."))
        partners = pickings.mapped("partner_id")
        if len(partners) > 1:
            raise UserError(_(
                "The selected receipts must share the same vendor, but %s were found.",
                len(partners),
            ))
        return pickings

    def action_create_vendor_bill(self):
        pickings = self._validate_billable_selection()
        return {
            "type": "ir.actions.act_window",
            "name": _("Upload Vendor Invoice"),
            "res_model": "stock.receipt.bill.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                **self.env.context,
                "active_model": "stock.picking",
                "active_ids": pickings.ids,
                "active_id": pickings[0].id,
            },
        }

    def _store_vendor_invoice_files(self, files):
        """Turn the files picked in the browser into attachments on the receipt.

        The payload is read client-side and sent through the ORM rather than an
        upload route, so nothing depends on the shape of a web controller.
        """
        attachments = self.env["ir.attachment"]
        picking = self[:1]
        for uploaded in files or []:
            data = uploaded.get("data")
            if not data:
                continue
            values = {
                "name": os.path.basename(uploaded.get("name") or "") or _("Vendor Invoice"),
                "datas": data,
                "res_model": "stock.picking",
                "res_id": picking.id,
            }
            if uploaded.get("mimetype"):
                values["mimetype"] = uploaded["mimetype"]
            attachments |= self.env["ir.attachment"].create(values)
        if attachments:
            # Linked to every receipt of the batch: one invoice can cover several,
            # and each of them should show the document it was billed with.
            self.vendor_invoice_ids = [fields.Command.link(a.id) for a in attachments]
        return attachments

    def _check_direct_bill_prerequisites(self):
        """The one-click flow has no dialog to fix a missing value in, so report
        what is missing instead of letting a database constraint surface."""
        self.ensure_one()
        if not self.partner_id:
            raise UserError(_(
                "Set the vendor on receipt %s before uploading its invoice.",
                self.name,
            ))
        journal = self.env["account.journal"].search(
            [("type", "=", "purchase"), ("company_id", "=", self.company_id.id)],
            limit=1,
        )
        if not journal:
            raise UserError(_(
                "No purchase journal is configured for %s.",
                self.company_id.display_name,
            ))

    def action_create_bill_from_files(self, files=None):
        """Entry point of the one-click upload: store the document, create the
        draft bill from the receipts, and open it.

        Reachable directly over RPC, so it checks the billing right itself rather
        than relying on the button being hidden.
        """
        if not self.env.user.has_group("account.group_account_invoice"):
            raise AccessError(_(
                "Creating a vendor bill from a receipt requires the Billing access right."
            ))
        pickings = self._validate_billable_selection()
        pickings[0]._check_direct_bill_prerequisites()
        attachments = pickings._store_vendor_invoice_files(files)
        wizard = self.env["stock.receipt.bill.wizard"].with_context(
            active_model="stock.picking",
            active_ids=pickings.ids,
        ).create({})
        if attachments:
            wizard.attachment_ids = [fields.Command.set(attachments.ids)]
        move = wizard._create_bill()
        return {
            "type": "ir.actions.act_window",
            "name": _("Vendor Bill"),
            "res_model": "account.move",
            "res_id": move.id,
            "view_mode": "form",
            "views": [(self.env.ref("account.view_move_form").id, "form")],
            "target": "current",
        }

    def action_view_vendor_bills(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id(
            "account.action_move_in_invoice_type"
        )
        bills = self.vendor_bill_ids
        action["context"] = {"create": False}
        if len(bills) == 1:
            action["views"] = [(self.env.ref("account.view_move_form").id, "form")]
            action["res_id"] = bills.id
        else:
            action["domain"] = [("id", "in", bills.ids)]
        return action
