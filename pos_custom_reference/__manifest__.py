{
    'name': 'POS Custom Button - Référence',
    'version': '1.0',
    'category': 'Point of Sale',
    'summary': 'Bouton Référence dans le POS',
    'depends': ['point_of_sale'],
    'data': [
        'views/pos_order_views.xml',  
    ],
    #'assets': {
    #    'point_of_sale._assets_pos': [                      
    #        'pos_custom_reference/static/src/xml/reference_button.xml',
    #        'pos_custom_reference/static/src/js/reference_button.js',
    #    ],
    #},
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}