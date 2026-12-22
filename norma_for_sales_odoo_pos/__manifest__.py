# -*- coding: utf-8 -*-
{
    'name': "Module de Normalisation Ticket P.O.S",

    'summary': 
    """
        Normalisation de Ticket de caise dans le module P.O.S de l'ERP Odoo.
    """,

    'description': 
    """
        Ce module permet de normaliser les ticket émises dans le module P.O.S selon les normes de la DGI au BENIN.
    """,

    'author': "Jocha 🦉 - NetPro Consulting",
    'website': "",

    # Categories can be used to filter modules in modules listing
    # Check https://github.com/odoo/odoo/blob/18.0/odoo/addons/base/data/ir_module_category_data.xml
    # for the full list
    'category': 'P.O.S',
    'version': '1.2',

    # any module necessary for this one to work correctly
    # 'depends': ['base', 'sale', 'account', 'account_accountant', 'l10n_syscohada'],
    'depends': ['base', 'l10n_syscohada', 'point_of_sale', 'account'],

    # always loaded
    'data': [
        'security/security_groups.xml',
        'security/ir.model.access.csv',
        'data/ir_cron.xml',
        'views/res_company_view.xml',
        # 'views/taxesgroups_view.xml',
        # 'views/taxes_view.xml',
        #'views/account_move.xml',
        # 'views/sale_order_views.xml',
        # 'views/templates.xml',
        'views/pos_order_views.xml',
        #'views/pos_ticket_extension.xml',
    ],
    # only loaded in demonstration mode
    'demo': [],
    'license': 'LGPL-3',
    'installable': True,
    'auto_install': False,
    'application': True,
}
