# -*- coding: utf-8 -*-
{
    'name': "Demande de Produit et de Stock",
    'summary': "Demandes de produit (via Validations) et demandes de stock avec livraison",
    'description': """
Demande de Produit et de Stock
==============================

Demande de produit
-------------------
* Categorie de validation « Demande de produit ».
* Formulaire : designation, unite de mesure, caracteristique / description.
* A la soumission : activite planifiee pour le Responsable Achat et Creation Produit.
* Apres approbation : bouton « Creer le produit » reserve au Responsable.

Demande de stock
----------------
* Menu « Demandes de stock » dans l'Inventaire.
* Saisie produits + quantites + usage prevu + type recurrent/exceptionnel.
* Marquage « initie par la gerance » avec ruban.
* Transmise au Magasinier (activite planifiee, resolue a la fin).
* Verification = generation automatique de la livraison.
* Destinataires : BOULANGERIE, PATISSERIE, SNACKING, BOUTIQUE, MAGASIN.
* Blocage si stock insuffisant.
* Roles distincts : Demandeur != Magasinier.
""",
    'author': "OKE Henri",
    'category': 'Inventory/Inventory',
    'version': '19.0.13.0.0',
    'license': 'LGPL-3',
    'depends': ['base', 'mail', 'uom', 'product', 'stock', 'sale',
                'approvals'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/stock_request_sequence.xml',
        'data/approval_category_data.xml',
        'data/res_partner_data.xml',
        'wizards/stock_request_refuse_wizard_views.xml',
        'views/product_template_views.xml',
        'views/res_config_settings_views.xml',
        'views/res_company_views.xml',
        'views/approval_request_views.xml',
        'views/stock_request_views.xml',
        'views/res_users_views.xml',
        'views/stock_request_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'product_stock_request/static/src/js/stock_request_sound.js',
        ],
    },
    'application': False,
    'installable': True,
}
