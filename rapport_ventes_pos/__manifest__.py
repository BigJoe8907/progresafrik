{
    'name': 'Rapport Centralisé Ventes & POS',
    'version': '1.0',
    'category': 'Sales/Reporting',
    'summary': 'Module de rapport centralisé pour les ventes classiques et le Point de Vente (POS)',
    'description': """
Ce module permet d'assembler les informations des modules Ventes et Point de Vente
dans un endroit centralisé pour faciliter l'exportation et l'analyse des données.
    """,
    'author': 'Antigravity',
    'depends': ['sale', 'point_of_sale', 'product', 'stock', 'account'],
    'data': [
        'security/ir.model.access.csv',
        'data/report_cron.xml',
        'views/report_actions.xml',
        'views/sales_pos_report_views.xml',
        'views/report_configuration_views.xml',
        'wizard/sales_pos_report_wizard_views.xml',
    ],
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
