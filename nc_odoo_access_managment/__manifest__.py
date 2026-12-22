# -*- coding: utf-8 -*-
{
    'name': 'NC Odoo Access Management',
    'summary': 'Centralized user access, profiles and packs for Odoo 19.',
    'description': """
NC Odoo Access Management
=========================
Clean V19-native rewrite of an access-rights manager. Lets admins:
- Group rights into reusable Profiles (wrapping res.groups).
- Bundle restrictions in Access Packs and apply them per user/company.
- Hide menus, fields, buttons, tabs, filters and toolbar actions.
- Make fields readonly/required selectively.
- Apply dynamic record rules (domain access).
- Restrict create/write/unlink/export/archive at model level.
- Enforce password expiration with email reminders.
- Track session activity and audit changes on chosen models.
- Force-login (impersonate) users as admin for troubleshooting.
""",
    'author': 'NC Benin',
    'website': 'https://ncbenin.com',
    'category': 'Administration',
    'version': '19.0.1.3.0',
    'license': 'LGPL-3',
    'depends': ['base', 'web', 'mail', 'auth_signup', 'base_setup'],
    'external_dependencies': {
        'python': [],
    },
    'data': [
        'security/nc_security.xml',
        'security/ir.model.access.csv',
        'data/ir_cron_data.xml',
        'data/mail_template_data.xml',
        'views/nc_user_profile_views.xml',
        'views/nc_access_pack_views.xml',
        'views/nc_session_activity_views.xml',
        'views/nc_audit_log_views.xml',
        'views/res_users_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'nc_odoo_access_managment/static/src/js/action_menu_patch.js',
            'nc_odoo_access_managment/static/src/js/chatter_patch.js',
            'nc_odoo_access_managment/static/src/js/upload_button_patch.js',
            'nc_odoo_access_managment/static/src/js/model_crud_patch.js',
        ],
    },
    'application': True,
    'installable': True,
}
