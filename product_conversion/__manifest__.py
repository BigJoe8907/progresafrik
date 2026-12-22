# -*- coding: utf-8 -*-
{
    'name': "Conversion de produits",
    'summary': "Convertir un produit en un autre (ex. sac → kg) : sortie + "
               "entrée de stock automatiques",
    'description': """
Conversion de produits
=======================

Menu **Inventaire → Conversions**. On crée une conversion en choisissant :

* le **produit sortant** (consommé) + sa quantité (ex. 1 sac),
* le **produit entrant** (obtenu) + sa quantité (ex. 50 kg).

L'entrepôt est pré-rempli avec l'entrepôt principal de la société.

À la **confirmation**, le module crée et valide automatiquement :

* une **sortie** : le produit sortant quitte le stock (il diminue),
* une **entrée** : le produit entrant arrive en stock (il augmente),

via un emplacement virtuel de conversion. Un contrôle bloque la conversion
si le stock du produit sortant est insuffisant.
""",
    'author': "Netpro",
    'category': 'Inventory/Inventory',
    'version': '19.0.2.0.0',
    'license': 'LGPL-3',
    'depends': ['stock', 'mail'],
    'data': [
        'security/ir.model.access.csv',
        'data/sequence.xml',
        'views/product_conversion_views.xml',
        'views/res_users_views.xml',
    ],
    'application': False,
    'installable': True,
}
