# -*- coding: utf-8 -*-
{
    'name': "Approbation des achats directs",
    'summary': "Circuits d'approbation dynamiques sur les demandes d'achat "
               "direct",
    'description': """
Approbation des achats directs
==============================

Branche les demandes d'achat direct sur le moteur de circuits d'approbation
dynamiques, celui-la meme qui pilote les bons de commande. Les approbations
des deux circuits se parametrent et se suivent donc au meme endroit.

Fonctionnement
--------------
* Un **circuit d'approbation** se choisit sur la demande, tant qu'elle est en
  brouillon. Les circuits se definissent dans Approbations, avec leurs
  etapes, leurs approbateurs et leurs conditions (montant, produits, comptes
  analytiques, condition Python).
* A la **confirmation**, les etapes applicables sont generees et le premier
  approbateur est notifie.
* Le bouton **Autoriser** n'apparait qu'a l'approbateur de l'etape en cours.
  Chaque approbation fait avancer le circuit ; la demande ne passe en
  « A receptionner » qu'une fois **toutes** les etapes franchies.
* Le **refus** de la demande marque comme rejetees les etapes qui n'avaient
  pas encore tranche, en conservant les decisions deja prises.
* Un retour en brouillon efface les etapes : le circuit sera regenere a la
  confirmation suivante.
* La colonne **Approuvee par** recapitule les approbateurs ayant statue.

Activation
----------
Parametres > Approval Settings > Achats directs : Non, Facultatif ou
Obligatoire. Le reglage est propre a chaque societe et se retrouve aussi sur
la fiche societe, onglet « Achats directs ».
En mode obligatoire, une demande sans circuit ne peut pas etre confirmee.
""",
    'author': "OKE Henri",
    'category': 'Inventory/Purchase',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': [
        'xf_approval_route_base',
        'avance_achat',
    ],
    'data': [
        'views/res_config_settings_views.xml',
        'views/res_company_views.xml',
        'views/avance_achat_approval_route.xml',
    ],
    'application': False,
    'installable': True,
}
