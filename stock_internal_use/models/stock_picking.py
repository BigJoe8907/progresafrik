from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = "stock.picking"

    is_internal_use = fields.Boolean(
        string="Internal Consumption",
        related="picking_type_id.is_internal_use",
        store=True,
    )
    internal_use_date = fields.Date(
        string="Usage Date",
        default=fields.Date.context_today,
        copy=False,
        help="Day the goods were actually used, which is not always the day "
             "the transfer is encoded. The consumption report is built on it "
             "rather than on the validation date.",
    )
    internal_use_user_id = fields.Many2one(
        comodel_name="res.users",
        string="Warehouse Keeper",
        default=lambda self: self.env.user,
        copy=False,
        help="User taking the goods out of the stock for internal consumption.",
    )
    internal_use_warehouse_id = fields.Many2one(
        comodel_name="stock.warehouse",
        string="Warehouse",
        compute="_compute_internal_use_warehouse_id",
        store=True,
        readonly=False,
        check_company=True,
        domain="[('internal_use_type_id', '!=', False)]",
        help="Warehouse the goods are taken from. Picking another one switches "
             "the transfer to the Internal Consumption operation type of that "
             "warehouse, and to its stock.",
    )
    internal_use_recipient = fields.Char(
        string="Recipient",
        copy=False,
        help="Person the goods are handed over to. Free text, so it can name "
             "anyone, whether or not they have an Odoo account.",
    )
    internal_use_reason = fields.Char(
        string="Reason for Consumption",
        copy=False,
        help="What the goods are consumed for, in your own words. The "
             "consumption report groups on this text, so keeping the wording "
             "steady from one transfer to the next keeps the report readable.",
    )
    internal_use_source_id = fields.Many2one(
        comodel_name="stock.picking",
        string="Returned Consumption",
        copy=False,
        readonly=True,
        help="Internal use transfer this one puts back into stock.",
    )
    internal_use_return_ids = fields.One2many(
        comodel_name="stock.picking",
        inverse_name="internal_use_source_id",
        string="Returns to Stock",
        readonly=True,
    )
    internal_use_return_count = fields.Integer(
        string="Number of Returns",
        compute="_compute_internal_use_return_count",
    )

    @api.model
    def default_get(self, fields_list):
        """Coming from the Internal Consumption menu, spare the warehouse keeper
        the choice of the operation type: the one of the default warehouse, or
        the only one there is."""
        values = super().default_get(fields_list)
        if not self.env.context.get("internal_use_menu"):
            return values
        if values.get("picking_type_id"):
            return values
        warehouse = self.env.company.internal_use_warehouse_id
        if warehouse.internal_use_type_id:
            values["picking_type_id"] = warehouse.internal_use_type_id.id
            return values
        # No default set: a single operation type still makes the choice obvious.
        picking_types = self.env["stock.picking.type"].search([
            ("is_internal_use", "=", True),
            ("company_id", "in", self.env.companies.ids),
        ])
        if len(picking_types) == 1:
            values["picking_type_id"] = picking_types.id
        return values

    @api.depends("picking_type_id")
    def _compute_internal_use_warehouse_id(self):
        for picking in self:
            picking.internal_use_warehouse_id = picking.picking_type_id.warehouse_id

    @api.onchange("internal_use_warehouse_id")
    def _onchange_internal_use_warehouse_id(self):
        """Point the transfer at the Internal Consumption operation type of the chosen
        warehouse, so the goods really leave that warehouse."""
        for picking in self:
            warehouse = picking.internal_use_warehouse_id
            if not picking.is_internal_use or not warehouse:
                continue
            picking_type = warehouse.internal_use_type_id
            if not picking_type or picking_type == picking.picking_type_id:
                continue
            picking.picking_type_id = picking_type
            picking.location_id = picking_type.default_location_src_id
            picking.location_dest_id = picking_type.default_location_dest_id

    @api.depends("internal_use_return_ids.state")
    def _compute_internal_use_return_count(self):
        for picking in self:
            picking.internal_use_return_count = len(picking._get_open_internal_use_returns())

    def _get_open_internal_use_returns(self):
        return self.internal_use_return_ids.filtered(lambda p: p.state != "cancel")

    def _check_internal_use_returnable(self):
        """A consumption can go back to the stock once, and only once."""
        self.ensure_one()
        if not self.is_internal_use or self.internal_use_source_id:
            raise UserError(
                _("Only an internal consumption transfer can be returned to stock.")
            )
        if self.state != "done":
            raise UserError(
                _("The internal consumption transfer has to be validated before what it "
                  "took out can be returned to stock.")
            )
        if self._get_open_internal_use_returns():
            raise UserError(
                _("This internal consumption transfer was already returned to stock.")
            )

    def action_internal_use_return(self):
        """Put back into stock what was finally not consumed.

        The reverse transfer is left to validate, so the quantities can still be
        adjusted when only a part comes back.
        """
        self.ensure_one()
        self._check_internal_use_returnable()
        moves = self.move_ids.filtered(
            lambda move: move.state == "done" and move.quantity > 0
        )
        if not moves:
            raise UserError(
                _("There is nothing to put back into stock on this transfer.")
            )
        return_picking = self.env["stock.picking"].create({
            "picking_type_id": self.picking_type_id.id,
            "location_id": self.location_dest_id.id,
            "location_dest_id": self.location_id.id,
            "origin": _("Return of %s", self.name),
            "internal_use_source_id": self.id,
            "internal_use_user_id": self.internal_use_user_id.id,
            "internal_use_recipient": self.internal_use_recipient,
            "internal_use_reason": self.internal_use_reason,
            "company_id": self.company_id.id,
            "move_ids": [
                Command.create({
                    "product_id": move.product_id.id,
                    "product_uom_qty": move.quantity,
                    "product_uom": move.product_uom.id,
                    "location_id": self.location_dest_id.id,
                    "location_dest_id": self.location_id.id,
                    "picking_type_id": self.picking_type_id.id,
                    "company_id": self.company_id.id,
                })
                for move in moves
            ],
        })
        return_picking.action_confirm()
        return_picking.action_assign()
        return {
            "type": "ir.actions.act_window",
            "name": _("Return to Stock"),
            "res_model": "stock.picking",
            "res_id": return_picking.id,
            "view_mode": "form",
        }

    def action_view_internal_use_returns(self):
        self.ensure_one()
        returns = self._get_open_internal_use_returns()
        action = {
            "type": "ir.actions.act_window",
            "name": _("Returns to Stock"),
            "res_model": "stock.picking",
            "domain": [("id", "in", returns.ids)],
            "view_mode": "list,form",
        }
        if len(returns) == 1:
            action.update(view_mode="form", res_id=returns.id, domain=[])
        return action

    def action_open_internal_use_source(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Internal Consumption"),
            "res_model": "stock.picking",
            "res_id": self.internal_use_source_id.id,
            "view_mode": "form",
        }
