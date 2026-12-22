# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.
{
    'name' : 'Sale Order Automation',
    'version' : '1.1',
    'author': 'Craftsync Technologies',
    'category': 'Sales',
    'maintainer': 'Craftsync Technologies',
    'summary': """Enable auto sale workflow with sale order confirmation. Include operations like Auto Create Invoice, Auto Validate Invoice, Auto Transfer Delivery Order, and Auto Normalize Invoice.""",
    'description': """
        You can directly create invoice, set done to delivery order, and normalize invoices by single click.
    """,
    'website': 'https://www.craftsync.com/',
    'license': 'LGPL-3',
    'support': 'info@craftsync.com',
    'depends' : ['sale_stock', 'norma_for_sales_odoo'],
    'data': [
        'views/stock_warehouse.xml',
    ],
    'installable': True,
    'application': True,
    'auto_install': False,
    'images': ['static/description/main_screen.png'],
}
