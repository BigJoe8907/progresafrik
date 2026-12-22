# -*- coding: utf-8 -*-
{
    'name': "SOPAI - Invendus & Rapprochement",
    'summary': "Comptage des invendus (catégories autorisées), actions "
               "(destruction/don/transformation/remise en vente) et rapprochement",
    'description': """
Invendus & Rapprochement (boutique)
===================================
- **Invendus** : génération quotidienne (catégories productibles/transférables
  uniquement) du stock restant ; le vendeur saisit le physique invendu ;
  l'écart est calculé. Actions par produit : Destruction (rebut), Don
  (emplacement Don), Transformation (retour atelier), Remise en vente (reste).
  Génération séquentielle (J-1 obligatoire avant J).
- **Rapprochement** (à venir) : Reçu = Vendu + Invendus + Reste à vendre.
""",
    'author': "Netpro",
    'category': 'Inventory/Inventory',
    'version': '19.0.23.0.0',
    'license': 'LGPL-3',
    'depends': ['stock', 'point_of_sale', 'account', 'atelier'],
    'data': [
        'security/ir.model.access.csv',
        'security/invendus_record_rules.xml',
        'data/sequence.xml',
        'data/stock_locations.xml',
        'data/analytic_plans.xml',
        'report/sopai_invendus_report.xml',
        'report/sopai_reconciliation_report.xml',
        'wizard/sopai_invendus_treatment_split_views.xml',
        'views/product_template_views.xml',
        'views/sopai_invendus_views.xml',
        'views/sopai_invendus_treatment_views.xml',
        'views/sopai_invendus_return_views.xml',
        'views/sopai_invendus_disposal_views.xml',
        'views/sopai_invendus_transformation_views.xml',
        'views/sopai_reconciliation_views.xml',
        'views/res_users_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'installable': True,
}
