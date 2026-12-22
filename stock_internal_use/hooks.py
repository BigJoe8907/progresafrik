def post_init_hook(env):
    """Give the warehouses that already exist their Internal Consumption operation type.

    New warehouses get theirs from ``stock.warehouse.create``.
    """
    env["stock.warehouse"].search([])._create_internal_use_picking_type()
