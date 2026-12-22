{
    'name': 'PoS New Receipt Design',
    'version': '1.0.0',
    'category': 'Point of Sale',
    'summary': """Personnalisation avancée du ticket de caisse POS et gestion des Combos (Packs)""",
    'description': """
Ce module offre une personnalisation complète du ticket de caisse Odoo Point of Sale.
Fonctionnalités principales :
- Design du ticket personnalisé (MECEF, informations légales, mise en page).
- Gestion avancée des produits Combo (Packs) :
    - Prix fixe sur le Parent, gratuité forcée pour les enfants.
    - Masquage des prix/taxes pour les items enfants sur le ticket.
    - Sélection automatique du contenu du pack (sans popup).
    - Fusion automatique des packs identiques avec incrémentation de quantité.
    - Synchronisation des quantités entre Parent et Enfants.
    - Activation des Taxes sur les produits de type Combo.
    - Affichage du nom du Caissier actif au lieu de l'utilisateur connecté.
    """,
    'author': 'Jocha 🦉 - NetPro',
    'company': 'NetPro',
    'maintainer': 'Jocha',
    'website': 'https://github.com/cledeschateaux-benin/sonedib',
    'depends': ['point_of_sale', 'norma_for_sales_odoo_pos', 'account', 'pos_loyalty'],
    'data': [
        'security/ir.model.access.csv',
        'data/receipts.xml',
        'views/pos_receipt_views.xml',
        'views/res_config_settings_views.xml',
        'views/product_template_views.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'pos_new_receipt_design/static/src/js/main.js',
            'pos_new_receipt_design/static/src/xml/order_receipt.xml',
            'pos_new_receipt_design/static/src/js/combo_price_override.js',
            'pos_new_receipt_design/static/src/js/auto_combo_config.js',
            'pos_new_receipt_design/static/src/js/loyalty_fix.js',
            'pos_new_receipt_design/static/src/js/pos_store_patch.js',
        ],
    },
    'images': ['static/description/banner.png'],
    'currency': 'XOF',
    'license': 'LGPL-3',
    'installable': True,
    'auto_install': False,
    'application': True
}
