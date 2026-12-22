# -*- coding: utf-8 -*-
{
    'name': "Grand Livre Général avec report Netpro",
    'summary': "Sort le Grand Livre Général natif au format Sage SOPAI "
               "(report, cumuls mensuels, solde, contrepartie, CDV) "
               "directement via les boutons PDF et Excel.",
    'description': """
Grand Livre Général avec report — format Sage
=============================================

Ce module se branche sur le **Grand Livre Général natif** d'Odoo Enterprise
(moteur account_reports). Dès qu'on clique sur **PDF** ou **Excel** depuis le
Grand Livre, la sortie adopte la présentation Sage SOPAI :

* ligne de **REPORT** (solde antérieur, contrepartie « ANTERIEUR ») ;
* écritures de la période avec **solde cumulé** ;
* sous-totaux **« Cumul du mois de … »** ;
* **TOTAL** par compte (report inclus) ;
* **Contrepartie** = code journal + n° d'écriture ;
* **CDV** = code analytique (ou « NV » si non ventilé).

Les filtres du rapport (période, journaux, société, brouillons) sont
respectés. Aucun nouveau menu : on utilise le Grand Livre habituel.
""",
    'author': "Netpro",
    'category': 'Accounting/Accounting',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': ['account_reports'],
    'data': [
        'data/general_ledger_report.xml',
        'report/gl_sage_templates.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'account_general_ledger_nc/static/src/sage_account_filter.xml',
        ],
    },
    'installable': True,
    'application': False,
}
