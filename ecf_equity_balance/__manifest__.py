# -*- coding: utf-8 -*-
{
    'name': 'ECF — Fix Balance Bénéfices Non Distribués',
    'summary': 'Crée automatiquement l\'écriture OD qui transfère le solde '
               '"Bénéfices/pertes non distribués" vers le compte SYSCOHADA '
               'approprié (1301 etc.) pour équilibrer la balance.',
    'author': 'BD2H',
    'category': 'Accounting',
    'version': '19.0.1.0.1',
    'license': 'LGPL-3',
    'depends': ['account'],
    'data': [
        'security/ir.model.access.csv',
        'views/views.xml',
    ],
    'installable': True,
    'application': False,
}
