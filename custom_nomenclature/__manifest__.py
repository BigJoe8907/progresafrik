{
    'name': 'Nomenclatures Personnalisées',
    'version': '1.0',
    'summary': 'Gestion de nomenclatures avec taux personnalisés',
    'description': """
        Permet de créer des nomenclatures douanières/fiscales
        et d'y associer des produits avec un taux (5%, 10%, 20%, etc.)
    """,
    'author': 'Jocha 🦉 - NetPro',
    'category': 'Inventory',
    'depends': ['base', 'product', 'purchase'],
    'data': [
        'data/sequence_line.xml',
        'security/ir.model.access.csv',
        'views/nomenclature_views.xml',
        'views/product_views.xml',
        'views/customs_declaration_views.xml',
        'views/dej_app_views.xml',
        'views/purchase_order_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': True,
}