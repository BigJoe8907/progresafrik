# -*- coding: utf-8 -*-
{
    'name': 'ECF — États Comptables et Financiers (DGI)',
    'summary': 'Génération des États Financiers SYSCOHADA sur le modèle DGI',
    'author': 'BD2H ecf',
    'category': 'Accounting/Reporting',
    'version': '19.0.32.0.0',
    'license': 'LGPL-3',
    'depends': ['base', 'account_accountant'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'views/views.xml',
    ],
    'assets': {},
    'installable': True,
    'application': False,
    'auto_install': False,
}
