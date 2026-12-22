# -*- coding: utf-8 -*-
{
    'name': 'Stock Antidatage et Alertes',
    'version': '19.0.3.0.0',
    'category': 'Inventory',
    'summary': "Operations de stock antidatees + alertes de stock (Odoo 19)",
    'description': """
Stock Antidatage et Alertes (architecture OCA)
==============================================
- Champ Date d'effet (date_backdating) sur stock.move.line et stock.quant
- Lors du Validate, la date d'effet est appliquee aux moves, move_lines,
  SVL (stock.valuation.layer) et ecritures comptables via le mecanisme
  natif Odoo (force_period_date).
- Wizard 'Remplir date d'effet' sur les pickings pour propager d'un coup
  la date sur toutes les operations.
- Inventaires antidates : sur la vue Inventaire physique, renseigner la
  Date d'effet sur la ligne. Le mouvement de regularisation sera cree
  a cette date.
- Alertes de stock : champ alert_qty sur la fiche produit, cron quotidien,
  email + activite + tableau de bord.
- Restriction par groupe utilisateur "Stock / Antidatage".
    """,
    'author': 'OKE Henri',
    'website': 'https://www.example.com',
    'license': 'LGPL-3',
    'depends': [
        'base',
        'stock',
        'product',
        'mail',
    ],
    'data': [
        'security/stock_backdate_groups.xml',
        'security/ir.model.access.csv',
        'data/mail_template_data.xml',
        'data/ir_cron_data.xml',
        'wizards/fill_date_backdating_views.xml',
        'wizards/stock_backdate_report_views.xml',
        'report/stock_at_date_report.xml',
        'views/stock_picking_views.xml',
        'views/stock_move_line_views.xml',
        'views/stock_quant_views.xml',
        'views/product_template_views.xml',
        'views/stock_alert_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
