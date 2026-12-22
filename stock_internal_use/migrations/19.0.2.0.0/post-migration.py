from odoo import SUPERUSER_ID, api

from odoo.addons.stock_internal_use.naming import set_localised_name


def migrate(cr, version):
    """Rename what the module named "Internal Use" before the wording changed.

    The operation type and the virtual location carry their name in the
    database, so renaming the source strings is not enough to reach them.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    warehouses = env["stock.warehouse"].search([])
    for picking_type in warehouses.mapped("internal_use_type_id"):
        set_localised_name(picking_type)
    companies = env["res.company"].search([])
    for location in companies.mapped("internal_use_location_id"):
        set_localised_name(location)
