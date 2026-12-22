# -*- coding: utf-8 -*-
{
    'name': "Rapport d'inventaire (théorique / compté / écart)",
    'summary': "Enregistre et imprime un rapport d'inventaire : stock théorique "
               "avant inventaire, quantité comptée, écart et valorisation.",
    'description': """
Rapport d'inventaire
====================
Depuis les Ajustements d'inventaire, sélectionnez les lignes comptées et
utilisez l'action « Rapport d'inventaire » : le module fige dans un
enregistrement réimprimable, pour chaque produit/emplacement :

* le stock théorique (quantité en stock avant l'inventaire),
* la quantité comptée,
* l'écart (compté − théorique),
* le coût unitaire et la valorisation de l'écart.

Le rapport reste consultable et imprimable (PDF) même après avoir
« Appliqué » l'ajustement dans Odoo.

Deux modes de génération :

* **À la volée** : sélection des lignes d'ajustement → action « Rapport
  d'inventaire » (théorique et compté exacts).
* **Par date** (menu « Générer par date d'inventaire ») : on choisit une
  date d'inventaire passée ; le module reconstitue le rapport depuis les
  mouvements appliqués (écart exact, théorique/compté reconstitués).
""",
    'author': 'Custom',
    'category': 'Inventory/Inventory',
    'version': '19.0.4.0.0',
    'license': 'LGPL-3',
    'depends': ['stock'],
    'data': [
        'security/ir.model.access.csv',
        'data/sequence.xml',
        'report/inventory_report.xml',
        'report/inventory_report_templates.xml',
        'views/stock_inventory_report_views.xml',
        'views/stock_inventory_report_wizard_views.xml',
        'views/stock_quant_action.xml',
    ],
    'installable': True,
    'application': False,
}
