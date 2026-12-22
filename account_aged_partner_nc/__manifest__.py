# -*- coding: utf-8 -*-
{
    'name': "Échéanciers Clients / Fournisseurs Netpro",
    'summary': "Sort les échéanciers (Aged Receivable / Aged Payable) au "
               "format Sage SOPAI, avec la DATE D'ÉCHÉANCE à l'écran et via "
               "les boutons PDF et Excel.",
    'description': """
Échéanciers clients / fournisseurs — format Sage
================================================

Se branche sur les rapports natifs **Aged Receivable** et **Aged Payable**.
Dès qu'on clique sur **PDF** ou **Excel**, la sortie adopte la présentation
Sage SOPAI et ajoute la **date d'échéance**, absente des colonnes natives :

N° Pièce · Date facture · **Échéance** · Compte · Libellé ·
Non échu · 1-30 j · 31-60 j · 61-90 j · 91-120 j · > 120 j · Total

Les lignes sont groupées **par partenaire** avec sous-totaux et un
**TOTAL GENERAL**. En-tête encadré (société, situation au, PAGE, édité)
répété à chaque page, en paysage.
""",
    'author': "Netpro",
    'category': 'Accounting/Accounting',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': ['account_reports'],
    'data': [
        'data/aged_report_columns.xml',
        'report/aged_sage_templates.xml',
    ],
    'installable': True,
    'application': False,
}
