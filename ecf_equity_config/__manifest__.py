# -*- coding: utf-8 -*-
{
    'name': 'ECF — Compte Bénéfices Non Distribués',
    'summary': 'Configure le compte SYSCOHADA correspondant au compte Odoo '
               '"Bénéfices/pertes non distribués" (equity_unaffected)',
    'author': 'BD2H',
    'category': 'Accounting',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['account'],
    'data': [
        'security/ir.model.access.csv',
        'views/res_config_settings_views.xml',
        'wizard/equity_transfer_wizard_views.xml',
    ],
    'installable': True,
    'application': False,
}
