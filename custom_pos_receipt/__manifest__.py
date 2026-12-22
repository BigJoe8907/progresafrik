# -*- coding: utf-8 -*-
{
    'name': 'Custom POS Receipt - Normalisation Bénin 🇧🇯',
    'version': '1.1.0',
    'summary': 'Ajoute les informations de normalisation (MECEFDGI, NIM, QR Code...) sur les reçus POS.',
    'author': 'Jocha 🦉 | NetPro Consulting',
    'website': 'https://www.netpro-consulting.com',
    'category': 'Point of Sale',
    'license': 'LGPL-3',
    'depends': ['point_of_sale', 'norma_for_sales_odoo_pos'],
    'data': [
        'views/pos_order_views.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'custom_pos_receipt/static/src/xml/custom_pos_receipt.xml',
            'custom_pos_receipt/static/src/js/custom_pos_receipt.js',
        ],
    },
    'images': ['static/description/banner.png'],
    'installable': True,
    'application': False,
    'auto_install': False,
    'maintainer': 'Jocha 🦉',
    'support': 'support@netpro-consulting.com',
    'description': """
Personnalisation du reçu POS avec normalisation DGID :
------------------------------------------------------
✅ Ajout du QR Code sur le reçu  
✅ Affichage du Code MECEFDGI, NIM, date de normalisation, compteurs, etc.  
✅ Compatible avec Odoo 18 Point of Sale  
✅ Design responsive pour les imprimantes thermiques  

Par **Jocha 🦉 - NetPro Consulting**
    """,
}
