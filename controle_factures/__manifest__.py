# -*- coding: utf-8 -*-
{
    'name': "Controle des Factures",
    'summary': "Empeche la comptabilisation d'une facture fournisseur sans reception validee",
    'description': """
Controle des Factures Fournisseurs
==================================

Bloque la comptabilisation (_post) d'une facture / avoir fournisseur si :

* la facture est rattachee a un ou plusieurs bons de commande,
* et ces bons de commande contiennent des produits physiques
  (i.e. des receptions sont attendues),
* mais aucune reception n'a encore ete validee.

Affiche egalement un ruban et une banniere « Reception manquante » sur la
facture concernee.

Cas exemptes :
* Factures sans rattachement a un BC (saisie manuelle, services divers).
* BC composes uniquement de services (aucune reception attendue).
""",
    'author': "OKE Henri",
    'category': 'Accounting/Purchase',
    'version': '19.0.2.2.0',
    'license': 'LGPL-3',
    'depends': [
        'base',
        'mail',
        'purchase',
        'stock',
        # Fournit purchase.order.picking_ids (pont achat/stock) dont dépend
        # le calcul de « reception_missing ». Sans cette dépendance explicite,
        # le champ peut être chargé avant purchase_stock → @depends cassé.
        'purchase_stock',
        'account',
    ],
    'data': [
        'views/account_move_views.xml',
    ],
    'application': False,
    'installable': True,
}
