# -*- coding: utf-8 -*-

{
    'name': 'Rapport CA par Caissier',
    'version': '19.0.1.1.0',
    'summary': 'Générer un rapport PDF des commandes par caissier avec une date de début et de fin',
    'category': 'Point of Sale',
    'depends': ['point_of_sale', 'norma_for_sales_odoo_pos'],
    'data': [
        'security/ir.model.access.csv',
        'wizard/rapport_ca_wizard_views.xml',
        'report/rapport_ca_report_views.xml',
        'report/rapport_ca_report_template.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'rapport_ca/static/src/xml/pivot_button.xml',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
    'license': 'LGPL-3',
}
