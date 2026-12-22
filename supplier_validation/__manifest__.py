# -*- coding: utf-8 -*-
{
    'name': "Validation des Fournisseurs",
    'summary': "Referencement des fournisseurs et circuit "
               "d'approbation",
    'description': """
Validation des Fournisseurs
===========================

Roles
-----
Trois roles hierarchiques, a choisir sur la fiche utilisateur :

* **Soumissionnaire** : cree les fiches fournisseurs et leurs comptes
  bancaires, joint les pieces et les soumet. Ne valide jamais.
* **Directeur** : valide les fournisseurs et verifie les comptes bancaires.
  Il peut aussi creer et soumettre, mais ne peut pas valider ce qu'il a
  lui-meme cree ou soumis.
* **Administrateur du module** : cumule tous les roles et peut valider ses
  propres saisies. A reserver a une ou deux personnes.

Referencement
-------------
* Trois etats : Brouillon -> A valider -> Valide (+ Refuse).
* Identification exigee avant soumission : IFU (13 chiffres), RCCM, adresse,
  telephone, categorie fournisseur, nature des produits ou services,
  conditions de paiement et au moins une piece justificative.
* Les vendeurs de marche sans identification fiscale sont declares
  « fournisseur informel » : IFU et RCCM ne sont alors pas exiges.
* Un Directeur valide ou refuse (avec motif), avec activite planifiee.
* Demandeur != valideur : la personne qui cree la fiche ou qui la soumet ne
  peut pas la valider elle-meme.
* Un fournisseur non valide ne peut pas etre utilise sur un bon de commande
  ni sur une facture fournisseur (ruban et banniere).
* Justification du recours durable a un fournisseur unique.
* Onglet « Liste de prix » sur la fiche fournisseur.

Activation par societe
----------------------
Le circuit s'active societe par societe (fiche societe, onglet
« Referencement fournisseurs », case « Activer la validation des
fournisseurs »). Tant qu'il n'est pas active, la creation d'un fournisseur
ne declenche aucune validation et aucun blocage sur les commandes ni les
factures de cette societe. Les autres controles (demandeur != valideur,
identification exigee) se reglent au meme endroit.
""",
    'author': "OKE Henri",
    'category': 'Inventory/Purchase',
    'version': '19.0.8.0.0',
    'license': 'LGPL-3',
    'depends': ['base', 'mail', 'product', 'purchase', 'account'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'wizards/supplier_validation_refuse_wizard_views.xml',
        'views/res_partner_views.xml',
        'views/res_company_views.xml',
        'views/purchase_order_views.xml',
        'views/account_move_views.xml',
        'views/purchase_menu_views.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'application': False,
    'installable': True,
}
