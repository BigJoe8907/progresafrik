# -*- coding: utf-8 -*-
{
    'name': "Plan de tresorerie",
    'summary': "Plan de tresorerie glissant sur 13 semaines, detail quotidien "
               "des deux premieres, chaque montant relie a sa piece",
    'description': """
Plan de tresorerie (lot 1)
==========================

Remplace l'echeancier quotidien sous Excel par un etat unique, recalcule a
la demande dans Odoo :

* **Soldes par compte** : solde bancaire rapproche, disponible (net des
  cheques et virements emis non debites), capacite de paiement (part
  inutilisee des lignes de credit confirmees), date du dernier releve,
  lignes non rapprochees, fiabilite du solde du jour.
* **13 semaines glissantes** (lundi -> dimanche, semaine en cours incluse) :
  solde initial, encaissements, decaissements par rubrique et priorite
  (P1 incompressible, P2 exploitation, P3 differable), solde final, seuil
  d'alerte, marge et capacite.
* **Semaines 1 et 2 au jour le jour** : jours clotures (reel), jours en
  cours (caisse ouverte : prevision maintenue + alerte), jours a prevoir.
* **Premiere date de tension** : premier jour ou le solde projete ne couvre
  plus les echeances.

Sources automatiques, sans double compte
----------------------------------------

* ventes boutiques : 8 dernieres observations du meme jour (semaines
  completes, dates atypiques ecartees), min et max retires, moyenne des six
  autres x coefficient saisonnier, ventilee par moyen de paiement ; le reel
  remplace la prevision des que toutes les sessions du jour sont cloturees ;
* creances clients et factures fournisseurs ouvertes (reliquat seul,
  avances non lettrees imputees, litiges motives hors prevision, arrieres en
  semaine 1 sauf report valide) ;
* commandes fournisseurs confirmees : seule la part non encore facturee ;
* demandes d'achat direct autorisees (si le module est installe) ;
* depenses recurrentes, remplacees par la facture reelle de la periode ;
* achats courants par famille (farine, beurre, gasoil...) : besoin habituel
  de la periode moins ce qui est deja facture, commande ou autorise, jamais
  negatif ; la periode du besoin et la date de paiement sont distinctes ;
* saisies exceptionnelles, integrees apres validation par la direction
  (autovalidation interdite).

Un cheque emis diminue le disponible des son emission ; son debit au
rapprochement ne le deduit pas une seconde fois. Une autorisation de
decouvert n'est jamais un encaissement.

Tableau de bord
---------------

Page d'accueil de l'application : tresorerie disponible, capacite, point
bas des 13 semaines, courbe du solde projete face au seuil, encaissements
et decaissements par semaine, repartition par rubrique, les 14 prochains
jours, les prochains decaissements, les comptes et les alertes a traiter.
Chaque element ouvre les flux ou la piece qui le justifient.

Historique, ecarts et alertes
-----------------------------

Chaque lundi a 8 h (heure de Cotonou), le plan est fige dans une version
non modifiable et non supprimable. La semaine ecoulee, puis chaque premier
lundi le mois ecoule, sont compares a la version de leur premier lundi ; les
depenses sans prevision sont isolees une par une. En cours de semaine, un
paiement imprevu, ou superieur de plus de 10 % a la prevision, alerte le RAF
et la direction.

Roles
-----

Lecture, RAF, direction : par le groupe de l'utilisateur, et au besoin
societe par societe (Configuration > Roles par societe).
""",
    'author': "OKE Henri",
    'category': 'Accounting/Accounting',
    'version': '19.0.2.1.1',
    'license': 'LGPL-3',
    'depends': [
        'account',
        'purchase',
        'point_of_sale',
        'mail',
    ],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/tresorerie_rubrique_data.xml',
        'data/ir_cron_data.xml',
        'views/tresorerie_plan_views.xml',
        'views/tresorerie_flux_views.xml',
        'views/tresorerie_compte_views.xml',
        'views/tresorerie_saisie_views.xml',
        'views/tresorerie_recurrent_views.xml',
        'views/tresorerie_achat_famille_views.xml',
        'views/tresorerie_config_views.xml',
        'views/res_partner_views.xml',
        'views/account_move_views.xml',
        'views/purchase_order_views.xml',
        'views/tresorerie_pilotage_views.xml',
        'views/tresorerie_habilitation_views.xml',
        'views/tresorerie_arbitrage_views.xml',
        'views/tresorerie_analyse_views.xml',
        'views/tresorerie_ia_views.xml',
        'report/tresorerie_plan_report.xml',
        'report/tresorerie_scenario_report.xml',
        'views/tresorerie_tableau_bord_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'plan_tresorerie/static/src/tableau_bord/**/*',
        ],
    },
    'installable': True,
    'application': True,
}
