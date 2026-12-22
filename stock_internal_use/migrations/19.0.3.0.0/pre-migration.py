"""Turn the reason into free text, keeping what was already recorded.

Done in raw SQL and before the module is loaded, because the many2one has to
disappear along with its foreign key: the reasons it points to are deleted when
the model goes away, and the constraint would refuse it.
"""


def _column_exists(cr, table, column):
    cr.execute(
        """
        SELECT 1 FROM information_schema.columns
        WHERE table_name = %s AND column_name = %s
        """,
        (table, column),
    )
    return bool(cr.fetchone())


def _column_type(cr, table, column):
    cr.execute(
        """
        SELECT data_type FROM information_schema.columns
        WHERE table_name = %s AND column_name = %s
        """,
        (table, column),
    )
    row = cr.fetchone()
    return row[0] if row else None


def migrate(cr, version):
    if not _column_exists(cr, "stock_picking", "internal_use_reason_id"):
        return

    cr.execute(
        "ALTER TABLE stock_picking ADD COLUMN IF NOT EXISTS internal_use_reason varchar"
    )

    # The name of a reason is translated, so it is stored as a json map.
    name_type = _column_type(cr, "stock_internal_use_reason", "name")
    if name_type == "jsonb":
        name_expr = "COALESCE(r.name ->> 'fr_FR', r.name ->> 'en_US')"
    elif name_type:
        name_expr = "r.name"
    else:
        name_expr = None

    if name_expr:
        cr.execute(
            """
            UPDATE stock_picking sp
               SET internal_use_reason = {name}
              FROM stock_internal_use_reason r
             WHERE r.id = sp.internal_use_reason_id
               AND sp.internal_use_reason IS NULL
            """.format(name=name_expr)
        )

    cr.execute("ALTER TABLE stock_picking DROP COLUMN internal_use_reason_id")

    # Let Odoo drop the model and its table on its own: the reasons were loaded
    # with noupdate, so they would otherwise survive their own model.
    cr.execute(
        """
        DELETE FROM ir_model_data
         WHERE module = 'stock_internal_use'
           AND model = 'stock.internal.use.reason'
        """
    )
