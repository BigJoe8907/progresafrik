# -*- coding: utf-8 -*-
{
    'name': "POS - Acomptes de commande",
    'summary': "Encaisser un acompte de commande en caisse sans reçu "
               "normalisé, puis l'imputer sur la vente au retrait",
    'description': """
Acomptes de commande (point de vente)
=====================================
Le client passe commande et verse un acompte :

- **Encaissement en caisse** : bouton « Acompte client » dans le POS. Le
  caissier saisit le client, le montant, le mode de paiement et une note
  (contenu de la commande, date de retrait). AUCUNE commande POS n'est créée,
  donc **aucun reçu normalisé DGI n'est émis** : seul un reçu d'acompte
  interne est imprimé.
- **Recette du jour** : en espèces, l'acompte entre dans le tiroir (mouvement
  de caisse visible au brouillard) et il est attendu au décompte de clôture.
  Aucune écriture comptable n'est passée à ce moment.
- **Comptabilité à la CLÔTURE de session** : Odoo passe les écritures de la
  session, acomptes compris — débit de la trésorerie (571 via le compte
  transitoire du journal de caisse, soldé par lettrage), crédit du compte
  « Clients, avances et acomptes reçus » (419100).
- **Retrait** : la commande est saisie normalement en caisse et le mode de
  paiement « Acompte » impute le solde disponible du client (plafonné par le
  serveur), le client règle la différence. La vente est **facturée** : à la
  clôture, l'avance est soldée par le compte client (débit 419100 / crédit
  411). Le ticket normalisé est émis une seule fois, pour la vente complète.
- **Non-retrait** : remboursement de l'acompte en caisse (sortie de caisse
  immédiate + écriture inverse passée à la clôture).
""",
    'author': "Netpro",
    'category': 'Sales/Point of Sale',
    'version': '19.0.2.4.0',
    'license': 'LGPL-3',
    'depends': ['point_of_sale', 'account'],
    'data': [
        'security/ir.model.access.csv',
        'data/sequence.xml',
        'report/pos_acompte_report.xml',
        'views/pos_acompte_views.xml',
        'views/pos_payment_method_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'pos_acompte/static/src/js/acompte_receipt.js',
            'pos_acompte/static/src/js/acompte_popup.js',
            'pos_acompte/static/src/js/acompte_recap.js',
            'pos_acompte/static/src/js/closing_acompte.js',
            'pos_acompte/static/src/js/navbar_acompte.js',
            'pos_acompte/static/src/js/payment_acompte.js',
            'pos_acompte/static/src/xml/acompte_receipt.xml',
            'pos_acompte/static/src/xml/acompte_popup.xml',
            'pos_acompte/static/src/xml/acompte_recap.xml',
            'pos_acompte/static/src/xml/closing_acompte.xml',
            'pos_acompte/static/src/xml/navbar_acompte.xml',
            'pos_acompte/static/src/xml/acompte_select.xml',
        ],
    },
    'installable': True,
}
