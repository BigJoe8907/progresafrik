# -*- coding: utf-8 -*-
{
    'name': "Module de Normalisation",

    'summary': 
    """
        Normalisation de factures dans le module Comptabilité de l'ERP Odoo.
    """,

    'description': 
    """
        Ce module permet de normaliser les factures émises dans le module Comptabilité selon les normes de la DGI au BENIN.
    """,

    'author': "BD2H",
    'website': "",

    # Categories can be used to filter modules in modules listing
    # Check https://github.com/odoo/odoo/blob/18.0/odoo/addons/base/data/ir_module_category_data.xml
    # for the full list
    'category': 'Accounting',
    'version': '1.1',

    # any module necessary for this one to work correctly
    # 'depends': ['base', 'sale', 'account', 'account_accountant', 'l10n_syscohada'],
    'depends': ['base', 'sale', 'account', 'l10n_syscohada'],

    # always loaded
    'data': [
        'security/security_groups.xml',
        'security/ir.model.access.csv',
        'views/res_company_view.xml',
        # 'views/taxesgroups_view.xml',
        # 'views/taxes_view.xml',
        'views/account_move.xml',
        # 'views/sale_order_views.xml',
        # 'views/templates.xml',
        #'views/pos_order_views.xml',
    ],
    # only loaded in demonstration mode
    'demo': [],
    'license': 'LGPL-3',
    'installable': True,
    'auto_install': False,
    'application': True,
}
