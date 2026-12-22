# -*- coding: utf-8 -*-
{
    'name': "Separation des Fonctions",
    'summary': "Controles techniques de separation des taches dans le circuit Achats",
    'description': """
Separation des Fonctions
================================

Implemente les regles de separation des fonctions de la procedure
 :

* Acheteur != Receptionnaire : empeche la validation d'une reception
  fournisseur par l'acheteur ou le createur du bon de commande.
* Comptable != Payeur : empeche la validation d'un paiement fournisseur
  par la personne qui a comptabilise la facture.
* Createur fournisseur != Payeur : empeche la validation d'un paiement
  envers un fournisseur cree par la meme personne.
* Role **Controleur (lecture seule)** : menu dedie d'audit avec acces en
  lecture seule aux bons de commande, factures fournisseurs, paiements,
  receptions, stocks, fournisseurs et demandes de validation.

Roles du circuit Achats (a attribuer a chaque personne) :
* **Acheteur** : ne peut pas valider les receptions fournisseurs.
* **Receptionnaire** : valide les receptions.
* **Comptable** : comptabilise les factures, ne peut pas valider de paiement.
* **Caissier** : valide les paiements, dans la limite des plafonds especes.

Workflow de paiement (factures fournisseurs) :
* Le bouton « Payer » est CACHE tant que la facture n'est pas approuvee.
* A l'echeance, un bouton « Soumettre pour paiement » apparait.
* Deux validateurs (definis sur la societe) approuvent successivement ;
  le paiement n'est possible qu'apres la double validation.

Plafonds especes (paiements fournisseurs, mode especes uniquement) :
* Plafond journalier (defaut 100 000) et hebdomadaire (defaut 250 000),
  parametrables sur la societe ; blocage si le cumul serait depasse.

Trace technique :
* Champ `posted_by_id` sur account.move : memorise la personne ayant
  comptabilise la facture fournisseur.
""",
    'author': "OKE Henri",
    'category': 'Inventory/Purchase',
    'version': '19.0.5.1.0',
    'license': 'LGPL-3',
    'depends': [
        'base',
        'mail',
        'purchase',
        'stock',
        'account',
        'approvals',
    ],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'views/account_move_views.xml',
        'views/account_payment_views.xml',
        'views/res_company_views.xml',
        'views/controller_menus.xml',
    ],
    'application': False,
    'installable': True,
}
