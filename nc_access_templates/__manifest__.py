# -*- coding: utf-8 -*-
{
    'name': 'NC Access Management - Templates & Password Policy',
    'summary': 'Pack templates + password policy add-on for NC Access Management.',
    'description': """
NC Access Management - Templates & Password Policy
===================================================
Adds:
- Ready-to-use Access Pack templates (one click to clone into a real pack)
- Configurable password policy (length, complexity, history, min age)
""",
    'author': 'NC Benin',
    'website': 'https://ncbenin.com',
    'category': 'Administration',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['nc_odoo_access_managment'],
    'data': [
        'security/ir.model.access.csv',
        'data/nc_pack_templates.xml',
        'data/nc_pack_template_rules.xml',
        'views/nc_pack_template_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': False,
}
