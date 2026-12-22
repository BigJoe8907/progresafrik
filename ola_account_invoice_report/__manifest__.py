# -*- coding: utf-8 -*-
{
    'name': "OLA - Modèle de facture",
    'summary': "Modèle de facture personnalisé (design OLA / Nomade)",
    'description': """
Modèle de facture OLA
=====================
Ajoute un rapport PDF « Facture OLA » sur les factures (account.move),
reproduisant la maquette : cadre et coins roses, grand titre FACTURE,
émetteur / destinataire, tableau des lignes, bloc règlement + totaux
(HT / TVA / Remise / TTC) et mentions légales.

Accessible via le menu Imprimer d'une facture. Les données (logo, dates,
n°, société, client, lignes, banque, totaux) proviennent de la facture.
""",
    'author': "Netpro",
    'category': 'Accounting/Accounting',
    'version': '19.0.4.0.1',
    'license': 'LGPL-3',
    'depends': ['account', 'sale', 'purchase', 'qrcodeShow'],
    'data': [
        'views/res_config_settings_views.xml',
        'report/ola_common.xml',
        'report/invoice_report.xml',
        'report/sale_report.xml',
        'report/purchase_report.xml',
    ],
    'installable': True,
}
