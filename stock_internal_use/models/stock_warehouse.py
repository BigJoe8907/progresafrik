from odoo import _, api, fields, models

from ..naming import set_localised_name

# Places the Internal Consumption card after the standard ones on the
# Inventory overview.
INTERNAL_USE_SEQUENCE = 15


class StockWarehouse(models.Model):
    _inherit = "stock.warehouse"

    internal_use_type_id = fields.Many2one(
        comodel_name="stock.picking.type",
        string="Internal Consumption Operation Type",
        check_company=True,
        copy=False,
    )

    @api.model_create_multi
    def create(self, vals_list):
        warehouses = super().create(vals_list)
        warehouses._create_internal_use_picking_type()
        return warehouses

    def _create_internal_use_picking_type(self):
        """Each warehouse gets its own operation type, so a consumption always
        leaves the stock location of the warehouse it was encoded in."""
        sequences = self.env["ir.sequence"].sudo()
        picking_types = self.env["stock.picking.type"].sudo()
        for warehouse in self:
            if warehouse.internal_use_type_id:
                continue
            location = warehouse.company_id._get_internal_use_location()
            sequence = sequences.create({
                "name": _("%s Sequence internal consumption", warehouse.name),
                "prefix": warehouse.code + "/USI/",
                "padding": 5,
                "company_id": warehouse.company_id.id,
            })
            picking_type = picking_types.create({
                "name": _("Internal Consumption"),
                "code": "internal",
                "sequence_code": "USI",
                "sequence_id": sequence.id,
                "sequence": INTERNAL_USE_SEQUENCE,
                "company_id": warehouse.company_id.id,
                "warehouse_id": warehouse.id,
                "default_location_src_id": warehouse.lot_stock_id.id,
                "default_location_dest_id": location.id,
                "is_internal_use": True,
            })
            set_localised_name(picking_type)
            warehouse.sudo().internal_use_type_id = picking_type
