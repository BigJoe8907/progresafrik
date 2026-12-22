# -*- coding: utf-8 -*-
{
    'name': "Balance Générale Netpro",
    'summary': "Sort la Balance Générale native au format Sage SOPAI "
               "(ouverture / mouvements / soldes, sous-totaux 3 et 2 chiffres, "
               "total général) via les boutons PDF et Excel.",
    'description': """
Balance Générale — format Sage
==============================

Se branche sur la **Balance Générale native** d'Odoo Enterprise. Dès qu'on
clique sur **PDF** ou **Excel**, la sortie adopte la présentation Sage SOPAI :

* colonnes Débit/Crédit Ouverture, Débit/Crédit Mvt Ann., Solde
  Débiteur/Créditeur ;
* sous-totaux par compte à 3 chiffres puis à 2 chiffres ;
* ligne « mouvement net » sur les sous-totaux mixtes ;
* TOTAL GENERAL + « Difference = … » ;
* en-tête (titre encadré, société, période, PAGE, édité) répété à chaque
  page, en paysage.

Réutilise le filtre « Comptes » du module account_general_ledger_nc.
""",
    'author': "Netpro",
    'category': 'Accounting/Accounting',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': ['account_reports', 'account_general_ledger_nc'],
    'data': [
        'report/balance_sage_templates.xml',
    ],
    'installable': True,
    'application': False,
}
