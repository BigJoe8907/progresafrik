# -*- coding: utf-8 -*-
{
    'name': "Alertes du Circuit Achats",
    'summary': "Detection automatique d'anomalies sur les achats",
    'description': """
Alertes du Circuit Achats
=========================

Anomalies sur les commandes
* Prix inhabituel (ecart > seuil par rapport au dernier prix fournisseur)
* Quantite excessive (qte > seuil x moyenne historique)
* Frequence anormale (meme produit/fournisseur dans la fenetre)
* Changement du fournisseur habituel d'un produit
* Reception non conforme (signalement manuel)
* Stock theorique negatif (cron quotidien)
* Multiplication d'achats inities par la gerance (cron quotidien)

Anomalies sur le referencement fournisseur
* Fournisseur cree puis paye immediatement (cron quotidien)
* Doublon de fournisseur : IFU, RCCM, compte bancaire ou nom equivalent
  (cron quotidien)
* Creation ou modification de coordonnees bancaires (immediat)
* Recours durable a un fournisseur unique sans justification (cron mensuel)
* Modification d'un fournisseur valide par une personne non habilitee
  (immediat)

Multi-societes
* Chaque alerte porte la societe dont les donnees l'ont declenchee, et n'est
  visible que depuis cette societe.
* Les crons mesurent societe par societe : concentration des achats, achats
  inities par la gerance, stock negatif.
* Les doublons de fournisseurs font exception : les fiches etant partagees,
  l'alerte n'est rattachee a aucune societe et reste visible de partout.

Workflow : Nouvelle -> Prise en compte -> Resolue (ou Ecartee).
Notification au Responsable des alertes via activite.

Configuration des seuils via Parametres systeme (prefixe alertes_achats.).
""",
    'author': "OKE Henri",
    'category': 'Inventory/Purchase',
    'version': '19.0.2.3.0',
    'license': 'LGPL-3',
    'depends': ['base', 'mail', 'product', 'purchase', 'stock', 'account',
                'product_stock_request', 'supplier_validation'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'data/cron_data.xml',
        'views/purchase_alert_views.xml',
        'views/purchase_order_views.xml',
        'views/stock_picking_views.xml',
        'views/menus.xml',
    ],
    'application': False,
    'installable': True,
}
