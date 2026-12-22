# -*- coding: utf-8 -*-
{
    'name': 'NC Access Management - Dashboard',
    'summary': 'KPI dashboard for the NC Access Management suite.',
    'description': """
NC Access Management - Dashboard
=================================
Adds an Owl 3 client-action dashboard with live KPIs:

* Active users / Total Access Packs / Total Profiles
* Audit entries (today / this week)
* Passwords expiring soon / already expired
* Recent sessions (last 24h)
* Top audited models / top restricted models
""",
    'author': 'NC Benin',
    'website': 'https://ncbenin.com',
    'category': 'Administration',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['nc_odoo_access_managment'],
    'data': [
        'security/ir.model.access.csv',
        'views/nc_access_dashboard_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'nc_access_dashboard/static/src/js/dashboard.js',
            'nc_access_dashboard/static/src/xml/dashboard.xml',
            'nc_access_dashboard/static/src/scss/dashboard.scss',
        ],
    },
    'installable': True,
    'application': False,
}
