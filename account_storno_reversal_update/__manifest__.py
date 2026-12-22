{
    'name': 'Account Storno Reversal Update',
    'version': '1.0',
    'category': 'Accounting/Accounting',
    'summary': 'Force Storno Accounting for Reversals',
    'description': """
        This module forces Storno accounting (negative debits/credits) for reversals (credit notes)
        regardless of the country localization.
        It allows enabling Storno Accounting on the Company and ensures reversals respect this setting.
    """,
    'author': 'Jocha / Antigravity',
    'depends': ['account'],
    'data': [
        'views/res_config_settings_views.xml',
    ],
    'license': 'LGPL-3',
}
