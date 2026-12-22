# -*- coding: utf-8 -*-
{
    'name': "Demandes d'achat direct",
    'summary': "Demandes d'achat direct : autorisation, reception et "
               "facturation",
    'description': """
Demandes d'achat direct
=======================

Encadre les approvisionnements realises hors du circuit de commande
classique, en gardant la trace de qui demande, qui autorise, qui receptionne
et de ce qui a ete facture.

Circuit
-------
Brouillon -> A autoriser -> A receptionner -> Receptionnee -> Cloturee.

* **Demande** : demandeur, articles, quantites, entrepot, destination et
  motif du recours a l'achat direct.
* **Autorisation** : le valideur autorise la demande et le montant maximum.
  Demandeur different du valideur. L'autorisation genere aussitot une
  **reception en attente** pour les articles stockables.
* **Reception** : le receptionnaire saisit les quantites reellement recues
  sur la reception et la valide ; la colonne « Recu » de la demande se met a
  jour. Le receptionnaire ne peut pas etre le demandeur.
* **Facturation** : le comptable cree autant de factures fournisseurs que
  necessaire depuis la demande. Chaque passage ne porte que le reste a
  facturer, groupe par fournisseur. La colonne « Facture » suit l'avancement.
  Le paiement se fait ensuite normalement depuis la facture.

Indicateurs de reapprovisionnement
----------------------------------
Chaque ligne affiche, lues en direct dans l'analyse de reapprovisionnement :
classe ABC, profil de demande, alerte, stock disponible, stock de securite et
quantite a commander.

Origine de la demande
---------------------
Une demande peut etre saisie a la main, ou generee depuis le
**reapprovisionnement pilote par les ventes** : on selectionne les articles a
reapprovisionner et le bouton « Demande d'achat direct » cree une demande en
brouillon par entrepot, avec les quantites calculees, le fournisseur
principal et la destination correspondant a l'entrepot.

Reporting
---------
Analyse des demandes : quantites confirmees, recues et facturees, montants,
par demandeur, entrepot, article ou fournisseur.
""",
    'author': "OKE Henri",
    'category': 'Inventory/Purchase',
    'version': '19.0.5.3.0',
    'license': 'LGPL-3',
    'depends': [
        'base', 'mail', 'product', 'uom', 'stock', 'account',
        'product_stock_request', 'alertes_achats', 'reappro_pos',
    ],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/avance_achat_data.xml',
        'wizards/avance_achat_refuse_wizard_views.xml',
        'wizards/avance_achat_bill_wizard_views.xml',
        'wizards/avance_achat_correction_wizard_views.xml',
        'views/avance_achat_views.xml',
        'views/avance_achat_config_views.xml',
        'views/reappro_analysis_views.xml',
        'report/avance_achat_report_views.xml',
        'views/menus.xml',
    ],
    'application': True,
    'installable': True,
}
