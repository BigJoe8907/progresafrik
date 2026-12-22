# -*- coding: utf-8 -*-
{
    'name': 'NC Access Management - Audit Plus',
    'summary': 'Field-level diff + forensic timeline on top of NC audit log.',
    'description': """
NC Access Management - Audit Plus
==================================
Adds:
- Field-level diff (per-field old/new values) on every audit entry.
- Forensic timeline action — view the full history of a single record.
- Defensive base.write hook capturing pre-write values for any audited model.
""",
    'author': 'NC Benin',
    'website': 'https://ncbenin.com',
    'category': 'Administration',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['nc_odoo_access_managment'],
    'data': [
        'security/ir.model.access.csv',
        'views/nc_audit_field_change_views.xml',
        'views/nc_audit_log_inherit_views.xml',
    ],
    'installable': True,
    'application': False,
}
