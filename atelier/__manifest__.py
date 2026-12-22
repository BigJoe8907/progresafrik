# -*- coding: utf-8 -*-
{
    'name': "Atelier",
    'summary': "Production atelier (sans MRP) + transfert vers la boutique, "
               "restreint aux catégories autorisées",
    'description': """
Atelier
=======
- **Fiche de production** : l'atelier (pâtisserie / boulangerie) enregistre ce
  qu'il produit ; à la validation, le stock de l'atelier augmente (mouvement
  depuis un emplacement virtuel « Production », sans MRP).
- **Bon de livraison atelier → boutique** : l'atelier envoie, la boutique
  valide / refuse la réception ; génère le transfert de stock.
- **Réception à l'aveugle** : la boutique ne voit pas les quantités envoyées ;
  elle saisit ce qu'elle a physiquement compté et le système génère les écarts
  (manque ou surplus), à confirmer par l'atelier.
- **Catégories autorisées** : seuls les produits des catégories configurées
  peuvent être produits et transférés.
""",
    'author': "Netpro",
    'category': 'Inventory/Inventory',
    'version': '19.0.14.0.0',
    'license': 'LGPL-3',
    'depends': ['stock', 'mail'],
    'data': [
        'security/ir.model.access.csv',
        'data/sequence.xml',
        'data/stock_locations.xml',
        'views/stock_warehouse_views.xml',
        'wizards/production_delivery_refuse_wizard_views.xml',
        'views/production_delivery_views.xml',
        'views/production_delivery_return_views.xml',
        'views/atelier_production_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'atelier/static/src/js/activity_beep.js',
        ],
    },
    'installable': True,
}
