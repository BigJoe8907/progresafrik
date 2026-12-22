"""Names of the records the module creates by hand.

Those records are created once, in the language of whoever installs the module,
and a `.po` file cannot reach them: they are not XML data. So the module carries
their translations itself.
"""

INTERNAL_USE = {
    "en": "Internal Consumption",
    "fr": "Consommation Interne",
}


def set_localised_name(record, names=INTERNAL_USE):
    """Name the record in every installed language it has a name for."""
    if not record._fields["name"].translate:
        # Nothing to translate: keep the language of the user at hand.
        lang = (record.env.user.lang or "en").split("_")[0]
        record.sudo().name = names.get(lang, names["en"])
        return
    for lang_code, _label in record.env["res.lang"].get_installed():
        name = names.get(lang_code.split("_")[0])
        if name:
            record.sudo().with_context(lang=lang_code).name = name
