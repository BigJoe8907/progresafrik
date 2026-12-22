from odoo import fields, models


class StockLocation(models.Model):
    _inherit = "stock.location"

    is_internal_use_location = fields.Boolean(
        string="Internal Consumption Location",
        help="Virtual location receiving the goods the warehouse keeper consumes "
             "internally. The moves in and out of it feed the internal "
             "consumption report.",
    )

    def _apply_internal_use_account(self):
        """Mirror the company setting on the location.

        Odoo re-qualifies the goods sent to a location holding a valuation
        account as a charge on that account, so posting it here is enough to get
        the consumption booked, and a return to stock reversed.
        """
        for location in self:
            if not location.is_internal_use_location:
                continue
            account = location.company_id.internal_use_account_id
            location.sudo().with_company(
                location.company_id
            ).valuation_account_id = account.id
