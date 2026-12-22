# -*- coding: utf-8 -*-
{
    'name': "Grand Livre des Partenaires Netpro",
    'summary': "Sort le Grand Livre des Partenaires natif au format Sage "
               "SOPAI (report, cumuls, solde, contrepartie) via les boutons "
               "PDF et Excel — une page par partenaire.",
    'description': """
Grand Livre des Partenaires — format Sage
=========================================

Se branche sur le Grand Livre des Partenaires natif d'Odoo Enterprise. Dès
qu'on clique sur **PDF** ou **Excel**, la sortie adopte la présentation Sage,
identique au Grand Livre Général mais groupée **par partenaire** :

* on choisit un partenaire (filtre Partenaires natif) ;
* on voit toutes ses opérations, avec ligne de **REPORT** (solde antérieur),
  **solde cumulé**, **cumuls mensuels** et **TOTAL** ;
* une page par partenaire, en-tête répété à chaque page.
""",
    'author': "Netpro",
    'category': 'Accounting/Accounting',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['account_reports'],
    'data': [
        'report/pl_sage_templates.xml',
    ],
    'installable': True,
    'application': False,
}
