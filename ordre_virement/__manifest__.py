# -*- coding: utf-8 -*-
{
    'name': 'Ordre de Virement',
    'version': '19.0.14.2.0',
    'category': 'Human Resources/Payroll',
    'summary': 'Ordres de virement des salaires et export Excel, pour toute banque',
    'description': """
Ce module permet de :

- Gérer la liste des banques des employés (banques du Bénin livrées).
- Configurer les comptes bancaires sur la fiche employé.
- Générer, depuis un lot de paie, un ordre de virement PDF par banque, à
  signer et à remettre.
- Exporter les virements du lot en Excel — matricule, nom, banque, compte
  ou RIB, montant, libellé, avec un total par banque — pour la saisie
  groupée sur le portail de n'importe quelle banque.
    """,
    'author': 'Antigravity',
    'depends': ['hr', 'hr_payroll'],
    'data': [
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'wizard/hr_virement_wizard_views.xml',
        'views/ordre_virement_bank_views.xml',
        'views/ordre_virement_payslip_run_views.xml',
        'views/ordre_virement_ecran_views.xml',
        'views/virement_report.xml',
        'views/virement_report_templates.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'ordre_virement/static/src/scss/ordre_virement_ecran.scss',
        ],
    },
    'post_init_hook': 'creer_les_banques',
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
