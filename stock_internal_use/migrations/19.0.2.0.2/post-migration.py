from odoo import SUPERUSER_ID, api

from odoo.addons.stock_internal_use.naming import set_localised_name

MODULE = "stock_internal_use"

# Menus and actions come from XML data, so their label lives in the translation
# of the record, not in the record itself. They are rewritten by hand here in
# case the module terms cannot be reloaded.
LABELS = {
    "menu_stock_internal_use_picking": {
        "en": "Internal Consumption",
        "fr": "Consommation Interne",
    },
    "action_stock_internal_use_picking": {
        "en": "Internal Consumption",
        "fr": "Consommation Interne",
    },
    "menu_stock_internal_use_report": {
        "en": "Internal Consumption",
        "fr": "Consommation Interne",
    },
    "action_stock_internal_use_report": {
        "en": "Internal Consumption",
        "fr": "Consommation Interne",
    },
    "menu_stock_internal_use_reason": {
        "en": "Reasons for Internal Consumption",
        "fr": "Raisons de consommation interne",
    },
    "action_stock_internal_use_reason": {
        "en": "Reasons for Internal Consumption",
        "fr": "Raisons de consommation interne",
    },
}


def _reload_module_terms(env):
    """Load the translations of the module over the ones already stored.

    Updating a module leaves the existing translations alone, so every French
    term of the previous wording would survive the rename: the menus, but also
    the labels and the help of the fields.
    """
    langs = [code for code, _label in env["res.lang"].get_installed()]
    module = env["ir.module.module"].search([("name", "=", MODULE)])
    try:
        module._update_translations(overwrite=True)
        return True
    except AttributeError:
        pass
    try:
        env["ir.module.module"]._load_module_terms(
            [MODULE], langs, overwrite=True
        )
        return True
    except AttributeError:
        return False


def _rename_labels(env):
    for xml_id, names in LABELS.items():
        record = env.ref("%s.%s" % (MODULE, xml_id), raise_if_not_found=False)
        if record:
            set_localised_name(record, names)


def migrate(cr, version):
    """Carry the rename through to what the user actually reads."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    _reload_module_terms(env)
    _rename_labels(env)
