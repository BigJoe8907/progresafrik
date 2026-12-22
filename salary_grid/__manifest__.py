# -*- coding: utf-8 -*-
{
    'name': "Payroll: Salary Grid in Contract",

    'summary': "Add salary grid management in employee contracts",

    'description': """
        Register all salary grids of your enterprise and assign them
        to employee contracts. Automatically updates all employee salaries
        when a grid is modified. Tracks payroll mass per grid.
    """,

    'author': "HyD Freelance",
    'website': "https://",
    'category': 'Human Resources/Payroll',
    'version': '19.0.5.0.0',
    'license': 'LGPL-3',

    # Odoo 19 : hr_contract a été fusionné dans hr ; le salaire vit sur la
    # version de la fiche employé (hr.version), que la grille vient compléter.
    'depends': ['hr', 'hr_payroll'],

    'data': [
        # security
        'security/ir.model.access.csv',
        # views
        'views/menu.xml',
        'views/echelle_salariale_views.xml',
        'views/hr_contract_type_views.xml',
        'views/hr_version_views.xml',
        'views/categorie_salariale_views.xml',
        'views/echelon_salariale_views.xml',
        'views/grille_salaire_views.xml',
        # donnees : la grille officielle, chargee une seule fois (noupdate)
        'data/grille_salariale_benin.xml',
    ],

    'demo': [],
    'installable': True,
    'application': False,
    'auto_install': False,
    'price': 0,
    'currency': 'EUR',
    'images': ['static/images/main_screenshot.png'],
}
