{
    'name': 'Extension Impression pour Ventes',
    'version': '1.0',
    'category': 'Sales',
    'summary': 'Ajoute les boutons Imprimer de stock et account dans le formulaire des commandes de vente',
    'author': 'Netpro Conseil',
    'license': 'LGPL-3',
    'depends': ['sale', 'stock', 'account'],
    'data': [
        'views/sale_order_views.xml',
    ],
    'installable': True,
    'application': False,
}