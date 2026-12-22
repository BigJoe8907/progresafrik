# -*- coding: utf-8 -*-
{
    'name': "Encaissements du point de vente par mode de paiement",
    'summary': "Etat croise des encaissements par jour, par caisse et par mode de "
               "paiement, acomptes compris, pour le rapprochement avec les depots "
               "bancaires",
    'description': """
Encaissements du point de vente
===============================

Le modele des paiements du point de vente contient deja le montant, la date, la
session et le mode de paiement, mais Odoo n'en propose aucun etat croise : il
faut lire les lignes une par une et les reporter a la main dans un tableur.

Ce module ajoute ce qui manque :

* une vue croisee jour par jour, caisse par caisse, mode de paiement par mode de
  paiement ;
* une vue liste detaillee, un graphique et des filtres de periode ;
* un assistant d'export Excel et PDF sur une periode et une selection de caisses.

L'etat porte sur l'argent REELLEMENT encaisse, pas sur les reglements de
commandes. Les deux ne se confondent pas des lors que les acomptes de commande
sont utilises :

* un **acompte encaisse** ne cree aucun paiement de vente — c'est ce qui evite
  le recu normalise DGI — alors que l'argent est bien entre en caisse. Il est
  donc repris ici ;
* une **imputation d'acompte** sur la vente au retrait cree un paiement de
  vente, mais ne fait entrer aucun argent : elle solde le compte d'avances
  clients. Elle est donc exclue, sans quoi l'acompte serait compte deux fois ;
* un **remboursement d'acompte** est une sortie de caisse : il figure en
  negatif, au jour ou l'argent quitte le tiroir.

Le regroupement par journal donne le lien direct avec la comptabilite : chaque
mode de paiement alimente un journal, et c'est ce journal qui se rapproche du
releve bancaire ou du brouillard de caisse.

Emplacement : Point de vente > Analyse > Encaissements.
""",
    'author': "OKE Henri",
    'category': 'Sales/Point of Sale',
    'version': '19.0.2.0.0',
    'license': 'LGPL-3',
    # pos_acompte : les acomptes encaissés font partie de la recette du jour et
    # n'ont aucun paiement POS. Sans lui, l'état est faux dès qu'un acompte est
    # encaissé — la dépendance est donc voulue, pas accessoire.
    'depends': ['point_of_sale', 'pos_acompte'],
    'data': [
        'security/ir.model.access.csv',
        'report/report_encaissements.xml',
        'views/pos_encaissement_report_views.xml',
        'wizard/pos_encaissement_wizard_views.xml',
        'views/menus.xml',
    ],
    'application': False,
    'installable': True,
}
