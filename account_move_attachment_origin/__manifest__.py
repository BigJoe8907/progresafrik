# -*- coding: utf-8 -*-
{
    'name': "Pièces jointes sur la pièce comptable",
    'summary': "Reporte les PJ des dépenses, bons de commande et factures "
               "sur l'écriture comptable",
    'description': """
Lorsqu'une pièce comptable (écriture) est comptabilisée, les pièces jointes
ajoutées sur les documents d'origine sont automatiquement copiées sur
l'écriture :
- Note de frais (dépense) -> écriture générée,
- Bon de commande d'achat -> facture fournisseur,
- Bon de commande de vente -> facture client.

Ainsi le comptable retrouve tous les justificatifs directement sur la pièce.
""",
    'author': "Netpro",
    'category': 'Accounting/Accounting',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['account'],
    'data': [],
    'installable': True,
}
