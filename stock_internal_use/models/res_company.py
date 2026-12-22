from odoo import _, fields, models

from ..naming import set_localised_name


class ResCompany(models.Model):
    _inherit = "res.company"

    internal_use_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Internal Consumption Expense Account",
        help="Account charged when the warehouse keeper consumes goods "
             "internally. It is posted on the Internal Consumption virtual location, so "
             "Odoo books the consumption on its own. The product categories "
             "involved must use automated inventory valuation, otherwise no "
             "accounting entry is generated.",
    )
    internal_use_warehouse_id = fields.Many2one(
        comodel_name="stock.warehouse",
        string="Default Warehouse",
        domain="[('internal_use_type_id', '!=', False)]",
        help="Warehouse the internal consumption transfers start from. It only "
             "fills in a new transfer: the warehouse stays free to change on "
             "each of them.",
    )
    internal_use_location_id = fields.Many2one(
        comodel_name="stock.location",
        string="Internal Consumption Location",
        copy=False,
        help="Virtual location holding what the warehouse keeper consumed.",
    )

    def write(self, vals):
        res = super().write(vals)
        if "internal_use_account_id" in vals:
            for company in self:
                company._get_internal_use_location()._apply_internal_use_account()
        return res

    def _get_internal_use_location(self):
        """Return the virtual location of the company, creating it on first use."""
        self.ensure_one()
        if self.internal_use_location_id:
            return self.internal_use_location_id
        parent = self.env.ref(
            "stock.stock_location_locations_virtual", raise_if_not_found=False
        )
        location = self.env["stock.location"].sudo().create({
            "name": _("Internal Consumption"),
            "location_id": parent.id if parent else False,
            "usage": "inventory",
            "company_id": self.id,
            "is_internal_use_location": True,
        })
        set_localised_name(location)
        self.sudo().internal_use_location_id = location
        location._apply_internal_use_account()
        return location
