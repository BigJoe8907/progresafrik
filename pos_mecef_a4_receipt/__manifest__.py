{
    'name': 'POS MECEF - Reçu A4 (Rapport Facture)',
    'version': '1.0',
    'category': 'Point of Sale',
    'author': 'Jocha 🦉 | NetPro Consulting',
    'summary': 'Impression A4 du reçu POS normalisé MECEF',
    'depends': ['point_of_sale', 'norma_for_sales_odoo_pos', 'pos_discount'],
    'data': [
        'report/paperformat_a4.xml',
        'report/pos_a4_receipt_report.xml',
        'report/pos_a4_receipt_templates.xml',
        'views/sale_order_views.xml',
        'views/pos_order_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'pos_mecef_a4_receipt/static/src/js/ReceiptScreenA4.js',
        ],
    },
    'installable': True,
    'application': False,
}