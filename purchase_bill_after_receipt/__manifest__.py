# -*- coding: utf-8 -*-
{
    'name': "Facturation fournisseur après réception totale",
    'summary': "Empêche de charger/créer la facture fournisseur tant que la "
               "réception du bon de commande n'est pas totale",
    'description': """
Sur un bon de commande d'achat, tant que la réception n'est pas TOTALE
(receipt_status != 'full' et des produits restent à recevoir) :
- le bouton « Charger la facture » / « Créer une facture » (widget
  purchase_file_uploader) est masqué ;
- la méthode action_create_invoice est bloquée côté serveur.

Les bons de commande sans réception attendue (services) ne sont pas concernés.
""",
    'author': "Netpro",
    'category': 'Inventory/Purchase',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': ['purchase_stock'],
    'data': [
        'views/purchase_order_views.xml',
    ],
    'installable': True,
}
