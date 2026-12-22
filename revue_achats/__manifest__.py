# -*- coding: utf-8 -*-
{
    'name': "Revue des achats",
    'summary': "Historique des prix d'achat et revue periodique des "
               "fournisseurs",
    'description': """
Revue des achats
================

Suivi des prix
--------------
Historique unifie des prix d'achat, alimente par deux sources sans double
compte : les lignes de bons de commande confirmes et les factures
fournisseurs sans bon de commande (saisie directe, achats de marche
justifies par une avance).

Il permet de suivre, par article et par fournisseur :

* le dernier prix d'achat, sa date et le fournisseur concerne ;
* l'historique complet et le prix par fournisseur ;
* le prix moyen pondere sur la periode de reference ;
* l'evolution dans le temps et les variations significatives.

Les indicateurs apparaissent sur la fiche article (onglet « Prix d'achat »)
et un bouton ouvre l'historique detaille.

Revue periodique
----------------
Ecrans dedies aux points de la revue : principaux fournisseurs, nouveaux
fournisseurs, fournisseurs inactifs, doublons, changements de coordonnees
bancaires, fournisseurs crees puis rapidement payes, evolution des prix,
concentration des achats, achats hors procedure et recours a un fournisseur
unique.

Periodes parametrables via Parametres systeme :
``revue_achats.price_history_months`` (defaut 12) et
``revue_achats.review_months`` (defaut 12).
""",
    'author': "OKE Henri",
    'category': 'Inventory/Purchase',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': ['base', 'product', 'purchase', 'account', 'alertes_achats',
                'supplier_validation'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'report/purchase_price_history_views.xml',
        'views/revue_views.xml',
        'views/menus.xml',
    ],
    'application': False,
    'installable': True,
}
