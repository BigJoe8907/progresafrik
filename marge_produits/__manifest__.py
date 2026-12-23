# -*- coding: utf-8 -*-
{
    'name': "Analyse des marges et de la rentabilite produit",
    'summary': "Taux de marque par article, seuil minimal, anomalies de parametrage "
               "et tresorerie immobilisee",
    'description': """
Analyse des marges et de la rentabilite produit
===============================================

Calcule, pour chaque article, la marge brute unitaire et le taux de marque, et
les confronte a un seuil minimal parametrable (25 % par defaut).

Indicateurs
-----------
* Prix de vente HT catalogue, retraite des taxes incluses dans le prix
* Prix de vente HT reellement pratique, issu des tickets de caisse ou des
  commandes de vente
* Cout unitaire tel que valorise dans Odoo (cout moyen ou standard)
* Marge brute unitaire et taux de marque, sur les deux bases
* Marge totale degagee sur la periode et part dans le resultat
* Stock, valeur du stock immobilise et couverture en jours

Classement par couleur
----------------------
* Rouge  : taux de marque sous le seuil minimal
* Orange : taux dans la zone de vigilance
* Vert   : taux au-dessus de la zone de vigilance
* Gris   : calcul impossible, donnees manquantes ou incoherentes

Anomalies detectees
-------------------
Cout absent, cout superieur au prix de vente, stock negatif, stock dormant sans
vente. Un article sans cout fiable est signale comme anomalie a corriger, et non
credite d'une marge artificielle de 100 %.

Recommandations
---------------
Le module deduit du couple marge / volume une orientation : augmenter le prix,
mettre en avant, repositionner, arreter, ou corriger le parametrage.

Source des ventes
-----------------
Par defaut, les tickets de caisse s'il y en a sur la periode, sinon les
commandes de vente confirmees. La source peut aussi etre imposee, ou les deux
additionnees sans compter deux fois une commande reglee en caisse.

Elle se choisit aussi au moment de lancer le calcul.

Les ecrans se trouvent dans Ventes > Marges et rentabilite, et les parametres
dans Ventes > Configuration > Parametres.
""",
    'author': "OKE Henri",
    'category': 'Inventory/Inventory',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': ['base', 'product', 'stock', 'point_of_sale',
                'sale_management'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/cron_data.xml',
        'views/marge_analysis_views.xml',
        'wizard/marge_compute_wizard_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'marge_produits/static/src/css/marge_produits.css',
        ],
    },
    'application': False,
    'installable': True,
}
