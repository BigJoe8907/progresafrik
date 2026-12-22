# -*- coding: utf-8 -*-
{
    'name': "Réserve de monnaie",
    'summary': "Gestion de la réserve de monnaie : composition cible, "
               "billetage théorique/physique, mouvements comptabilisés "
               "(virements internes) et rapprochement",
    'description': """
Réserve de monnaie (fonds de monnaie)
=====================================

Suivi dédié de la réserve de monnaie de la boutique (recommandation CAC) :

* **Configuration** : compte de réserve (ex. 571200), compte de transfert
  de liquidités (585001), compte de virement « caisse → fonds », journal
  dédié, montant cible.
* **Virements internes systématiques** : deux comptes de trésorerie 57 ne
  se font jamais face ; chaque étape (caisse recette → fonds de caisse →
  réserve) passe par un compte de virement soldé aussitôt.
* **Composition cible** par dénomination (pièces et billets), avec
  classement **petite / grosse coupure**.
* **Sources de réapprovisionnement** : les banques auprès desquelles la
  réserve se réapprovisionne ; pour l'échange de coupures, également le
  guichet de la **BCEAO** ou une **autre** source à préciser. La source
  est choisie à chaque réapprovisionnement.
* **Bouton « Se réapprovisionner »** : prépare l'échange de coupures en
  sortant les grosses coupures disponibles et en faisant entrer les
  petites coupures manquantes par rapport à la composition cible, à
  montant strictement égal.
* **Mouvements** : alimentation (caisse → réserve), réapprovisionnement
  (réserve → caisse), change de grosses coupures, avec écritures de
  **virement interne** générées automatiquement.
* **Billetage** permanent : quantités et montants **théoriques** par
  dénomination (issus des mouvements) et **physiques** (inventaires).
* **Inventaires physiques** et suivi des **écarts** théorique / physique.
* **État de rapprochement** de la réserve à tout moment.

La réserve n'est pas un mode de paiement : elle ne peut pas servir à régler
des dépenses.
""",
    'author': "Netpro",
    'category': 'Accounting/Accounting',
    'version': '19.0.12.0.0',
    'license': 'LGPL-3',
    'depends': ['account', 'point_of_sale'],
    'data': [
        'security/ir.model.access.csv',
        'data/sequence.xml',
        'report/reserve_reconciliation_report.xml',
        'views/cash_reserve_views.xml',
        'views/cash_fund_views.xml',
    ],
    'application': True,
    'installable': True,
}
