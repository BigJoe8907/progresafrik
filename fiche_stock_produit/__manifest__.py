# -*- coding: utf-8 -*-
{
    'name': "Fiche de stock par produit",
    'summary': "Mouvements d'un produit sur une période : stock initial, "
               "entrées / sorties, stock restant après chaque mouvement, "
               "stock final",
    'description': """
Fiche de stock par produit
==========================
Reconstitue, pour un ou plusieurs produits et sur une période, le détail
chronologique des mouvements de stock :

* une ligne **Stock initial** (quantité en stock à la veille du début de
  période),
* une ligne par **mouvement** (date, référence, origine, partenaire,
  emplacement de départ / d'arrivée, lot, entrée, sortie) avec le
  **stock restant après ce mouvement**,
* une ligne **Stock final** qui doit correspondre au stock en cours.

Le périmètre est libre : toute la société, un entrepôt, ou un emplacement
précis (ses sous-emplacements inclus). Les mouvements internes au périmètre
sont ignorés puisqu'ils ne changent pas la quantité détenue.

Menu : Inventaire → Rapport → Fiche de stock. Export Excel disponible.
""",
    'author': "Netpro",
    'category': 'Inventory/Inventory',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['stock'],
    'data': [
        'security/ir.model.access.csv',
        'report/fiche_stock_report.xml',
        'views/fiche_stock_line_views.xml',
        'wizard/fiche_stock_wizard_views.xml',
    ],
    'installable': True,
}
