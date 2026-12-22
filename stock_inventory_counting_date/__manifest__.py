{
    'name': 'Inventaire physique - Date de comptage à l\'import',
    'version': '19.0.1.0.0',
    'summary': "Respecter la date de comptage indiquée à l'import d'un inventaire "
               "physique au lieu de forcer la date du jour sur les mouvements",
    'description': """
Date de comptage sur l'import d'inventaire physique
===================================================

Par défaut, lors de l'import d'un inventaire physique (Inventaire physique >
Action > Importer des enregistrements), Odoo date les mouvements de stock
générés à la date du jour, peu importe la date figurant sur la feuille
d'import.

Ce module ajoute un champ **Date de comptage** sur les ajustements d'inventaire
(stock.quant), importable colonne par colonne. Lorsqu'il est renseigné, les
mouvements de stock créés à l'application de l'inventaire (bouton « Appliquer »
ou « Appliquer à tout ») sont datés à cette date — ce qui pilote également la
date de valorisation comptable — au lieu de la date du jour.
""",
    'author': 'Jocha 🦉 - NetPro',
    'website': 'https://www.ncbenin.com/',
    'category': 'Inventory/Inventory',
    'depends': ['stock'],
    'data': [
        'views/stock_quant_views.xml',
    ],
    'images': ['static/description/icon.png'],
    'installable': True,
    'application': True,
    'auto_install': False,
    'license': 'LGPL-3',
}
