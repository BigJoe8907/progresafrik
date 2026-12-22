# -*- coding: utf-8 -*-
{
    'name': "Import d'inventaire physique",
    'summary': "Importer un comptage d'inventaire (XLSX/CSV) dans un entrepôt",
    'description': """
Import d'inventaire physique
============================

Assistant permettant de charger un fichier de comptage (XLSX ou CSV) et de
générer les quantités comptées sur les emplacements d'un entrepôt.

- Détection automatique des colonnes (référence, quantité, emplacement, lot)
- Rapprochement des produits par référence interne, code-barres ou nom
- Positionnement automatique de « inventory_quantity_set », que l'interface
  d'import standard d'Odoo ne renseigne pas (les onchange ne se déclenchent
  pas à l'import), ce qui est la cause habituelle des quantités restant à 0
- Rapport d'import détaillé ligne par ligne
- Application immédiate optionnelle
""",
    'author': "NETPRO CONSEIL SARL",
    'website': "https://www.netproconseil.com",
    'category': 'Inventory/Inventory',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': ['stock'],
    'external_dependencies': {'python': ['openpyxl']},
    'data': [
        'security/ir.model.access.csv',
        'wizard/stock_inventory_import_views.xml',
    ],
    'installable': True,
    'application': False,
}
