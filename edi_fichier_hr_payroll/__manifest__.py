# -*- coding: utf-8 -*-
{
    'name': "Fichier EDI - Paie (déclaration commune DGI-CNSS)",
    'summary': "Alimente la déclaration commune DGI-CNSS du module "
               "Fichier EDI à partir des fiches de paie",
    'description': """
Fichier EDI - Pont vers la paie (DGI-CNSS)
==========================================

Ce module complète « Fichier EDI - Annexes DGI Bénin » : la
déclaration commune DGI-CNSS (une ligne par salarié) est remplie
automatiquement à partir des fiches de paie validées de la période.

* Rémunération brute, avantages en nature et ITS lus sur les lignes de
  la fiche de paie (codes de règles salariales GROSS, ADVANTAGES, ITS ;
  modifiables via les paramètres système
  ``edi_fichier_hr_payroll.codes_gross`` / ``codes_benefits`` /
  ``codes_its``).
* Numéro d'employeur CNSS et taux de risques professionnels lus sur la
  société lorsque le module PaieBénin est installé.
* Nouveaux champs sur la fiche salarié : IFU et nature du contrat CNSS
  (liste officielle du classeur DGI).
""",
    'author': "OKE Henri",
    'category': 'Accounting/Localizations',
    'version': '19.0.4.0.0',
    'license': 'LGPL-3',
    'depends': [
        'edi_fichier',
        'hr_payroll',
    ],
    'data': [
        'views/hr_employee_views.xml',
        'views/edi_declaration_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': True,
}
