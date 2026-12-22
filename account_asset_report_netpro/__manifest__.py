# -*- coding: utf-8 -*-
{
    'name': "Tableau d'amortissement Netpro",
    'summary': "Sort le Tableau d'amortissement natif (Immobilisations) en "
               "présentation Netpro (titre encadré, en-tête société/période) "
               "via le bouton PDF.",
    'description': """
Tableau d'amortissement — format Netpro
=======================================

Se branche sur le « Tableau d'amortissement » natif d'Odoo (module
Immobilisations). Le bouton **PDF** sort la présentation Netpro :

* titre encadré « TABLEAU D'AMORTISSEMENT » ;
* en-tête société / [ Tous les sites ] / période / édité ;
* colonnes et lignes du rapport natif réutilisées telles quelles
  (caractéristiques de l'immo, immobilisations, amortissements).

Générique : s'applique à toute société utilisant le module Immobilisations.
""",
    'author': "Netpro",
    'category': 'Accounting/Accounting',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['account_reports', 'account_asset'],
    'data': [
        'report/asset_netpro_templates.xml',
    ],
    'installable': True,
    'application': False,
}
