# -*- coding: utf-8 -*-
{
    'name': "Facture normalisée NETPRO (e-MECeF)",
    'summary': "Modèle PDF de facture normalisée DGI Bénin : en-tête société, "
               "lignes avec groupes de taxation, totaux, montant en lettres et "
               "éléments de sécurité e-MECeF (code MECeF/DGI, NIM, compteurs, QR code).",
    'description': "Ajoute le rapport Facture normalisée (e-MECeF) au menu Imprimer "
                   "des factures et avoirs clients. Les éléments de sécurité "
                   "proviennent du module norma_for_sales_odoo.",
    'author': "Netpro Conseil",
    'website': "https://ncbenin.com",
    'category': 'Accounting/Accounting',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['account', 'norma_for_sales_odoo'],
    'data': [
        'report/facture_normalisee_templates.xml',
        'report/facture_normalisee_report.xml',
    ],
    'assets': {
        'web.report_assets_common': [
            'netpro_facture_normalisee/static/src/scss/facture_normalisee.scss',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
