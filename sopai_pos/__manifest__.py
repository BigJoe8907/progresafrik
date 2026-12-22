# -*- coding: utf-8 -*-
{
    'name': "SOPAI POS - Caisse",
    'summary': "Opérations de caisse CAI-002 (ouverture sur appro, sortie "
               "recette, sortie fond de caisse), billetage obligatoire, "
               "brouillard de caisse",
    'description': """
SOPAI - Point de vente
======================
Opérations de caisse (procédure CAI-002), entièrement dans le POS :

- Ouverture de caisse : billetage du fonds pré-rempli depuis le dernier
  bon de réapprovisionnement EXÉCUTÉ (module Réserve de monnaie), montant
  d'ouverture déduit du billetage.
- Sortie recette : décaissement de la recette espèces du jour (montant
  serveur verrouillé + billetage strictement égal).
- Sortie fond de caisse : remise du fonds avec saisie des coupures
  souhaitées en échange → création automatique d'un bon de
  réapprovisionnement (demande d'appro) dans la Réserve de monnaie.
- Billetage obligatoire à la clôture de la caisse.
- Justificatifs imprimés (bons de sortie) et brouillard de caisse par
  session.
- Compte de contrepartie dédié aux sorties de fond de caisse (à régler sur
  le point de vente) : ces écritures sont soldées d'office et ne remontent
  plus dans le rapprochement du journal de caisse, contrairement aux
  sorties de recette qui restent à rapprocher.

Le Cash In/Out natif d'Odoo reste disponible, intact, pour les mouvements
divers.
""",
    'author': "Netpro",
    'category': 'Sales/Point of Sale',
    'version': '19.0.27.0.0',
    'license': 'LGPL-3',
    'depends': ['point_of_sale'],
    'data': [
        'report/pos_session_brouillard.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'sopai_pos/static/src/js/cash_ops/billetage_grid.js',
            'sopai_pos/static/src/js/cash_ops/receipt.js',
            'sopai_pos/static/src/js/cash_ops/opening_popup.js',
            'sopai_pos/static/src/js/cash_ops/cash_out_popup.js',
            'sopai_pos/static/src/js/cash_ops/navbar_ops.js',
            'sopai_pos/static/src/js/billetage_mandatory.js',
            'sopai_pos/static/src/js/closing_brouillard.js',
            'sopai_pos/static/src/xml/cash_ops/billetage_grid.xml',
            'sopai_pos/static/src/xml/cash_ops/receipt.xml',
            'sopai_pos/static/src/xml/cash_ops/opening_popup.xml',
            'sopai_pos/static/src/xml/cash_ops/cash_out_popup.xml',
            'sopai_pos/static/src/xml/cash_ops/navbar_ops.xml',
            'sopai_pos/static/src/xml/closing_popup.xml',
        ],
    },
    'installable': True,
}
