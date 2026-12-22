from odoo import SUPERUSER_ID, api

from odoo.addons.stock_internal_use.naming import set_localised_name


def migrate(cr, version):
    """Rename what was created before the module carried its own translations.

    The operation type and the virtual location were named in the language of
    whoever installed the module, which left them in English on a French
    database.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    warehouses = env["stock.warehouse"].search([])
    for picking_type in warehouses.mapped("internal_use_type_id"):
        set_localised_name(picking_type)
    companies = env["res.company"].search([])
    for location in companies.mapped("internal_use_location_id"):
        set_localised_name(location)
