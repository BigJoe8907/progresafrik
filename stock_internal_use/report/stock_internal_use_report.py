from odoo import fields, models, tools


class StockInternalUseReport(models.Model):
    _name = "stock.internal.use.report"
    _description = "Internal Consumption Analysis"
    _auto = False
    _order = "date desc"

    date = fields.Date(
        string="Usage Date",
        readonly=True,
        help="Day the goods were used, as stated on the transfer. Moves "
             "recorded before this field existed fall back on the date they "
             "were validated.",
    )
    picking_id = fields.Many2one(
        comodel_name="stock.picking", string="Transfer", readonly=True,
    )
    picking_type_id = fields.Many2one(
        comodel_name="stock.picking.type", string="Operation Type", readonly=True,
    )
    product_id = fields.Many2one(
        comodel_name="product.product", string="Product", readonly=True,
    )
    product_categ_id = fields.Many2one(
        comodel_name="product.category", string="Product Category", readonly=True,
    )
    product_uom_id = fields.Many2one(
        comodel_name="uom.uom", string="Unit", readonly=True,
    )
    location_id = fields.Many2one(
        comodel_name="stock.location", string="Stock Location", readonly=True,
    )
    user_id = fields.Many2one(
        comodel_name="res.users",
        string="Warehouse Keeper",
        readonly=True,
        help="Warehouse keeper named on the transfer, or the user who encoded "
             "the move when none was named.",
    )
    warehouse_id = fields.Many2one(
        comodel_name="stock.warehouse", string="Warehouse", readonly=True,
    )
    recipient = fields.Char(string="Recipient", readonly=True)
    reason = fields.Char(string="Reason for Consumption", readonly=True)
    company_id = fields.Many2one(
        comodel_name="res.company", string="Company", readonly=True,
    )
    currency_id = fields.Many2one(
        comodel_name="res.currency", string="Currency", readonly=True,
    )
    quantity = fields.Float(
        string="Quantity",
        readonly=True,
        help="Quantity consumed, in the unit of the move. A return to stock "
             "counts negatively.",
    )
    value = fields.Monetary(
        string="Value",
        currency_field="currency_id",
        readonly=True,
        help="Value taken out of the stock. A return to stock counts "
             "negatively, so the total is the net consumption.",
    )

    def init(self):
        """Read the consumption straight from the moves.

        A move going to the Internal Consumption location is a consumption, a move
        coming back from it is a return, counted negatively so that any grouping
        shows the net consumption.
        """
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW {table} AS (
                SELECT
                    sm.id AS id,
                    COALESCE(sp.internal_use_date, sm.date::date) AS date,
                    sm.picking_id AS picking_id,
                    sm.picking_type_id AS picking_type_id,
                    sm.product_id AS product_id,
                    pt.categ_id AS product_categ_id,
                    sm.product_uom AS product_uom_id,
                    CASE
                        WHEN COALESCE(ldest.is_internal_use_location, FALSE)
                        THEN sm.location_id
                        ELSE sm.location_dest_id
                    END AS location_id,
                    COALESCE(sp.internal_use_user_id, sm.create_uid) AS user_id,
                    sp.internal_use_warehouse_id AS warehouse_id,
                    sp.internal_use_recipient AS recipient,
                    sp.internal_use_reason AS reason,
                    sm.company_id AS company_id,
                    rc.currency_id AS currency_id,
                    CASE
                        WHEN COALESCE(ldest.is_internal_use_location, FALSE)
                        THEN 1 ELSE -1
                    END * COALESCE(sm.quantity, 0) AS quantity,
                    CASE
                        WHEN COALESCE(ldest.is_internal_use_location, FALSE)
                        THEN 1 ELSE -1
                    END * ABS(COALESCE(sm.value, 0)) AS value
                FROM stock_move sm
                JOIN product_product pp ON pp.id = sm.product_id
                JOIN product_template pt ON pt.id = pp.product_tmpl_id
                JOIN stock_location lsrc ON lsrc.id = sm.location_id
                JOIN stock_location ldest ON ldest.id = sm.location_dest_id
                JOIN res_company rc ON rc.id = sm.company_id
                LEFT JOIN stock_picking sp ON sp.id = sm.picking_id
                WHERE sm.state = 'done'
                  AND (
                        COALESCE(ldest.is_internal_use_location, FALSE)
                     OR COALESCE(lsrc.is_internal_use_location, FALSE)
                  )
            )
        """.format(table=self._table))
