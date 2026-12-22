from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_is_zero


class StockReceiptBillWizard(models.TransientModel):
    _name = "stock.receipt.bill.wizard"
    _description = "Create a Vendor Bill from Receipts"

    company_id = fields.Many2one(
        comodel_name="res.company",
        string="Company",
        required=True,
        default=lambda self: self.env.company,
    )
    picking_ids = fields.Many2many(
        comodel_name="stock.picking",
        string="Receipts",
        required=True,
    )
    partner_id = fields.Many2one(
        comodel_name="res.partner",
        string="Vendor",
        required=True,
    )
    ref = fields.Char(
        string="Bill Reference",
        help="Number of the invoice issued by the vendor. It can also be filled "
             "in on the draft bill.",
    )
    invoice_date = fields.Date(
        string="Bill Date",
        required=True,
        default=fields.Date.context_today,
    )
    invoice_date_due = fields.Date(string="Due Date")
    journal_id = fields.Many2one(
        comodel_name="account.journal",
        string="Journal",
        required=True,
        compute="_compute_journal_id",
        store=True,
        precompute=True,
        readonly=False,
        domain="[('type', '=', 'purchase'), ('company_id', '=', company_id)]",
    )
    currency_id = fields.Many2one(
        comodel_name="res.currency",
        string="Currency",
        required=True,
        compute="_compute_currency_id",
        store=True,
        precompute=True,
        readonly=False,
    )
    fiscal_position_id = fields.Many2one(
        comodel_name="account.fiscal.position",
        string="Fiscal Position",
        compute="_compute_fiscal_position_id",
        store=True,
        precompute=True,
        readonly=False,
        check_company=True,
    )
    line_ids = fields.One2many(
        comodel_name="stock.receipt.bill.wizard.line",
        inverse_name="wizard_id",
        string="Bill Lines",
        compute="_compute_line_ids",
        store=True,
        readonly=False,
    )
    attachment_ids = fields.Many2many(
        comodel_name="ir.attachment",
        relation="stock_receipt_bill_wizard_attachment_rel",
        column1="wizard_id",
        column2="attachment_id",
        string="Vendor Invoice",
        help="Scanned vendor invoice, attached to the bill that will be created.",
    )
    amount_untaxed = fields.Monetary(compute="_compute_amounts", string="Untaxed Amount")
    amount_tax = fields.Monetary(compute="_compute_amounts", string="Taxes")
    amount_total = fields.Monetary(compute="_compute_amounts", string="Total")

    # ------------------------------------------------------------------
    # Defaults and computed fields
    # ------------------------------------------------------------------

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        pickings = self._get_active_pickings()
        if not pickings:
            return values
        pickings = pickings._validate_billable_selection()
        values.update({
            "picking_ids": [fields.Command.set(pickings.ids)],
            "company_id": pickings.company_id.id,
            "partner_id": pickings.partner_id[:1].id,
            "attachment_ids": [fields.Command.set(pickings.vendor_invoice_ids.ids)],
        })
        done_dates = [date for date in pickings.mapped("date_done") if date]
        if done_dates:
            values["invoice_date"] = fields.Date.context_today(self, max(done_dates))
        return values

    @api.model
    def _get_active_pickings(self):
        context = self.env.context
        if context.get("active_model") != "stock.picking":
            return self.env["stock.picking"]
        active_ids = context.get("active_ids") or (
            [context["active_id"]] if context.get("active_id") else []
        )
        return self.env["stock.picking"].browse(active_ids).exists()

    @api.depends("company_id")
    def _compute_journal_id(self):
        for wizard in self:
            wizard.journal_id = self.env["account.journal"].search(
                [("type", "=", "purchase"), ("company_id", "=", wizard.company_id.id)],
                limit=1,
            )

    @api.depends("journal_id", "company_id")
    def _compute_currency_id(self):
        for wizard in self:
            wizard.currency_id = (
                wizard.journal_id.currency_id or wizard.company_id.currency_id
            )

    @api.depends("partner_id", "company_id")
    def _compute_fiscal_position_id(self):
        for wizard in self:
            wizard.fiscal_position_id = self.env["account.fiscal.position"].with_company(
                wizard.company_id
            )._get_fiscal_position(wizard.partner_id)

    @api.depends("picking_ids", "partner_id", "currency_id", "fiscal_position_id")
    def _compute_line_ids(self):
        for wizard in self:
            wizard.line_ids = [fields.Command.clear()] + [
                fields.Command.create(values)
                for values in wizard._prepare_line_values()
            ]

    @api.depends("line_ids.price_subtotal", "line_ids.price_total")
    def _compute_amounts(self):
        for wizard in self:
            wizard.amount_untaxed = sum(wizard.line_ids.mapped("price_subtotal"))
            wizard.amount_total = sum(wizard.line_ids.mapped("price_total"))
            wizard.amount_tax = wizard.amount_total - wizard.amount_untaxed

    # ------------------------------------------------------------------
    # Line preparation
    # ------------------------------------------------------------------

    def _prepare_line_values(self):
        self.ensure_one()
        precision = self.env["decimal.precision"].precision_get("Product Unit of Measure")
        values = []
        for move in self.picking_ids.move_ids:
            if move.state != "done" or float_is_zero(
                move.quantity, precision_digits=precision
            ):
                continue
            product = move.product_id
            values.append({
                "move_id": move.id,
                "name": move.description_picking or product.display_name,
                "quantity": move.quantity,
                "price_unit": self._get_price_unit(move),
                "tax_ids": [fields.Command.set(self._get_taxes(product).ids)],
                "account_id": self._get_account(product).id,
            })
        return values

    def _get_taxes(self, product):
        self.ensure_one()
        taxes = product.supplier_taxes_id.filtered(
            lambda tax: tax.company_id == self.company_id
        )
        if self.fiscal_position_id:
            taxes = self.fiscal_position_id.map_tax(taxes)
        return taxes

    def _get_account(self, product):
        """Account the purchase has to be booked on.

        With periodic (manual) valuation the receipt posted nothing, so the bill
        carries the expense. With automated valuation the receipt already debited
        the stock account against the stock input account, which the bill clears.
        """
        self.ensure_one()
        template = product.product_tmpl_id.with_company(self.company_id)
        accounts = template.get_product_accounts(fiscal_pos=self.fiscal_position_id)
        valuation = product.categ_id.with_company(self.company_id).property_valuation
        if product.is_storable and valuation == "real_time":
            return accounts.get("stock_input") or accounts.get("expense")
        return accounts.get("expense")

    def _get_price_unit(self, move):
        """Best known purchase price for the received line, in the bill currency."""
        self.ensure_one()
        product = move.product_id
        date = self.invoice_date or fields.Date.context_today(self)
        seller = self._get_supplierinfo(move, date)
        if seller:
            price = seller.price * (1.0 - (seller.discount or 0.0) / 100.0)
            price = self._convert_uom_price(price, seller.product_uom_id, move.product_uom)
            source_currency = seller.currency_id or self.company_id.currency_id
        else:
            price = self._convert_uom_price(
                product.standard_price, product.uom_id, move.product_uom
            )
            source_currency = self.company_id.currency_id
        if not self.currency_id or source_currency == self.currency_id:
            return price
        return source_currency._convert(
            price, self.currency_id, self.company_id, date, round=False
        )

    def _get_supplierinfo(self, move, date):
        self.ensure_one()
        product = move.product_id
        return self.env["product.supplierinfo"].search(
            [
                ("partner_id", "=", self.partner_id.id),
                ("product_tmpl_id", "=", product.product_tmpl_id.id),
                ("min_qty", "<=", move.quantity),
                "|", ("product_id", "=", False), ("product_id", "=", product.id),
                "|", ("date_start", "=", False), ("date_start", "<=", date),
                "|", ("date_end", "=", False), ("date_end", ">=", date),
                "|", ("company_id", "=", False), ("company_id", "=", self.company_id.id),
            ],
            order="min_qty desc, price asc",
            limit=1,
        )

    @api.model
    def _convert_uom_price(self, price, from_uom, to_uom):
        # Guarded because the unit-of-measure API is the part of the ORM most
        # likely to move between versions; an unconverted price stays editable.
        if not from_uom or not to_uom or from_uom == to_uom:
            return price
        if hasattr(from_uom, "_compute_price"):
            return from_uom._compute_price(price, to_uom)
        return price

    # ------------------------------------------------------------------
    # Bill creation
    # ------------------------------------------------------------------

    def _create_bill(self):
        """Build the draft bill. Kept apart from the button so the one-click
        upload on the receipt can reuse it without going through the dialog."""
        self.ensure_one()
        self._check_can_create_bill()
        move = (
            self.env["account.move"]
            .with_company(self.company_id)
            .with_context(default_move_type="in_invoice")
            .create(self._prepare_bill_values())
        )
        self._attach_invoice_documents(move)
        # The bill is deliberately left in draft: posting it is the accountant's
        # decision, not the warehouse's.
        return move

    def action_create_bill(self):
        self.ensure_one()
        move = self._create_bill()
        return {
            "type": "ir.actions.act_window",
            "name": _("Vendor Bill"),
            "res_model": "account.move",
            "res_id": move.id,
            "view_mode": "form",
            "views": [(self.env.ref("account.view_move_form").id, "form")],
            "target": "current",
        }

    def _attach_invoice_documents(self, move):
        """Put the vendor invoice on the bill.

        A document uploaded on the receipt is copied rather than moved, so the
        receipt keeps the proof of what was delivered.
        """
        self.ensure_one()
        attachments = self.env["ir.attachment"]
        # Documents already sitting on the receipts count too: a bill covering
        # several receipts must carry every invoice it was built from.
        for attachment in self.attachment_ids | self.picking_ids.vendor_invoice_ids:
            if attachment.res_model == "stock.picking":
                attachments |= attachment.copy({
                    "res_model": "account.move",
                    "res_id": move.id,
                })
            else:
                attachment.write({"res_model": "account.move", "res_id": move.id})
                attachments |= attachment
        if attachments:
            move.message_post(attachment_ids=attachments.ids)

    def _check_can_create_bill(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_("There is nothing to bill on the selected receipts."))
        not_billable = self.picking_ids.filtered(
            lambda picking: not picking._is_directly_billable()
        )
        if not_billable:
            raise UserError(_(
                "These receipts can no longer be billed from Inventory:\n%s",
                "\n".join(not_billable.mapped("name")),
            ))
        billed = self.picking_ids.filtered(
            lambda picking: picking._get_open_vendor_bills()
        )
        if billed:
            raise UserError(_(
                "A vendor bill was created in the meantime for:\n%s",
                "\n".join(billed.mapped("name")),
            ))
        if len(self.picking_ids.company_id) > 1:
            raise UserError(_(
                "A single bill cannot cover receipts from different companies."
            ))
        without_account = self.line_ids.filtered(lambda line: not line.account_id)
        if without_account:
            raise UserError(_(
                "No account is set on these lines:\n%s",
                "\n".join(without_account.mapped("product_id.display_name")),
            ))

    def _prepare_bill_values(self):
        self.ensure_one()
        values = {
            "move_type": "in_invoice",
            "partner_id": self.partner_id.id,
            "journal_id": self.journal_id.id,
            "currency_id": self.currency_id.id,
            "invoice_date": self.invoice_date,
            "ref": self.ref,
            "invoice_origin": ", ".join(self.picking_ids.mapped("name")),
            "fiscal_position_id": self.fiscal_position_id.id or False,
            "receipt_picking_ids": [fields.Command.set(self.picking_ids.ids)],
            "invoice_line_ids": [
                fields.Command.create(line._prepare_invoice_line_values())
                for line in self.line_ids
            ],
        }
        if self.invoice_date_due:
            values["invoice_date_due"] = self.invoice_date_due
        return values


class StockReceiptBillWizardLine(models.TransientModel):
    _name = "stock.receipt.bill.wizard.line"
    _inherit = ["analytic.mixin"]
    _description = "Vendor Bill Line from a Receipt"

    wizard_id = fields.Many2one(
        comodel_name="stock.receipt.bill.wizard",
        string="Wizard",
        required=True,
        ondelete="cascade",
    )
    company_id = fields.Many2one(related="wizard_id.company_id")
    currency_id = fields.Many2one(related="wizard_id.currency_id")
    move_id = fields.Many2one(
        comodel_name="stock.move",
        string="Stock Move",
        required=True,
        ondelete="cascade",
    )
    # Derived from move_id rather than stored: a field the web client never has
    # to send back cannot be lost when the view hides it or a group strips it.
    picking_id = fields.Many2one(related="move_id.picking_id", string="Receipt")
    product_id = fields.Many2one(related="move_id.product_id", string="Product")
    product_uom_id = fields.Many2one(related="move_id.product_uom", string="Unit")
    name = fields.Char(string="Description", required=True)
    quantity = fields.Float(
        string="Quantity",
        required=True,
        digits="Product Unit of Measure",
    )
    price_unit = fields.Float(string="Unit Price", required=True, digits="Product Price")
    tax_ids = fields.Many2many(comodel_name="account.tax", string="Taxes")
    account_id = fields.Many2one(
        comodel_name="account.account",
        string="Account",
        required=True,
        domain="[('company_ids', 'in', company_id),"
               " ('account_type', 'not in', ('asset_receivable', 'liability_payable'))]",
    )
    price_subtotal = fields.Monetary(compute="_compute_amounts", string="Subtotal")
    price_total = fields.Monetary(compute="_compute_amounts", string="Total")

    @api.depends("quantity", "price_unit", "tax_ids", "currency_id")
    def _compute_amounts(self):
        for line in self:
            taxes = line.tax_ids.compute_all(
                line.price_unit,
                currency=line.currency_id,
                quantity=line.quantity,
                product=line.product_id,
                partner=line.wizard_id.partner_id,
            )
            line.price_subtotal = taxes["total_excluded"]
            line.price_total = taxes["total_included"]

    def _prepare_invoice_line_values(self):
        self.ensure_one()
        return {
            "display_type": "product",
            "product_id": self.product_id.id,
            "name": self.name,
            "quantity": self.quantity,
            "product_uom_id": self.product_uom_id.id,
            "price_unit": self.price_unit,
            "account_id": self.account_id.id,
            "tax_ids": [fields.Command.set(self.tax_ids.ids)],
            "analytic_distribution": self.analytic_distribution or False,
        }
