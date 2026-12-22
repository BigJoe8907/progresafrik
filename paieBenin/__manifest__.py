{
    'name': 'PaieBénin',
    'version': '19.0.49.0.0',
    'category': 'Human Resources/Payroll',
    'summary': 'Adaptation de la paie pour le Bénin',
    'description': """
Module de Paie pour le Bénin.
- Calcul de l'ITS : barème progressif paramétrable depuis Configuration > Paie.
- Cotisations CNSS (salariale, patronale) et VPS : taux et plafond paramétrables.
- Gestion des primes, avantages en nature, 13ème/14ème mois et primes exceptionnelles.
- Redevance audiovisuelle SRTB (CGI art. 125-2) : 1 000 F en mars, 3 000 F en juin.
- Heures supplémentaires : saisie en prestations natives, majoration par tranche
  (41e-48e h, au-delà de 48 h, nuit, dimanche et jours fériés) portée par le
  taux du type de prestation, donc modifiable sans toucher au code.
- Import Excel des éléments variables (primes, heures supplémentaires).
- Bulletin de paie PDF A4 sur une page : en-tête société, identification du
  salarié, rubriques en part salariale / patronale, décompte des heures,
  cumuls annuels et congés payés.
- Contrôle de cohérence des lots et tableau de synthèse (masse salariale, charges).
- Génération de l'écriture comptable de paie.
- Prorata automatique d'entrée et de sortie en cours de mois, sur les jours
  calendaires ou en trentièmes, figé sur le bulletin au calcul de la feuille.
- Assurance maladie obligatoire (décret 2025-672) : prime par salarié, part
  employeur paramétrable (80 % minimum), part salariale retenue sur le net.
- IFU du salarié (13 chiffres) imprimé sur le bulletin ; contrôle bloquant
  avant déclaration DGI-CNSS ; jours travaillés / assimilés CNSS portés par
  le type de prestation.

Le brut imposable a une définition unique, partagée par les règles de
cotisation et par l'assiette de l'impôt : une prime ne peut plus entrer dans
la CNSS sans entrer dans l'ITS.
    """,
    'author': 'Josias EDDIE',
    'depends': ['hr_payroll', 'hr', 'account', 'hr_holidays'],
    'data': [
        'security/ir.model.access.csv',
        'data/hr_payroll_data.xml',
        'data/departure_reasons.xml',
        'report/paperformat.xml',
        'report/payslip_report.xml',
        'report/payslip_template.xml',
        'report/documents_depart.xml',
        'views/hr_payslip_views.xml',
        'views/res_config_settings_views.xml',
        'views/hr_work_entry_type_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'paieBenin/static/src/js/payslip_run_form_patch.js',
        ],
    },
    'installable': True,
    'application': True,
    'post_init_hook': 'post_init_hook',
    'license': 'LGPL-3',
}
