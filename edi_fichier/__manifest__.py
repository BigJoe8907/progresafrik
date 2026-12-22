# -*- coding: utf-8 -*-
{
    'name': "Fichier EDI - Annexes DGI Bénin (AIB, TVA, TVATE, PRNR, RIRF, DGI-CNSS)",
    'summary': "Remplit automatiquement les modèles EDI de la DGI Bénin",
    'description': """
Fichier EDI - Annexes fiscales DGI Bénin
=========================================

Ce module remplit automatiquement, à partir des factures enregistrées
dans Odoo (et de la paie pour la DGI-CNSS), les classeurs modèles
officiels de la Direction Générale des Impôts (DGI) du Bénin :

* Annexe AIB   : Acompte sur l'Impôt assis sur les Bénéfices
* Annexe TVA   : Taxe sur la Valeur Ajoutée (déductions / achats)
* Annexe TVATE : Retenue de TVA des tiers étrangers
* Annexe PRNR  : Retenue sur les prestations rendues par des non-résidents
* Annexe RIRF  : Retenue sur les revenus fonciers (loyers)
* DGI-CNSS     : Déclaration commune DGI-CNSS (salariés) — collecte
  automatique depuis la paie avec le module edi_fichier_hr_payroll

Principe
--------
Le module utilise les classeurs officiels (edi-annexe-<CODE>.xlsm)
comme modèles. Il injecte les données dans la feuille « SAISIE » en
préservant intégralement les macros VBA, les boutons, les formules et
les feuilles de référence. Il vous suffit ensuite d'ouvrir le fichier
et de cliquer sur « Génération du XML ».

Les modèles peuvent être soit embarqués dans le dossier templates/
du module, soit importés depuis Odoo (menu Configuration ▸ Modèles
EDI). L'import dans Odoo a priorité sur le modèle embarqué.

Fonctionnalités
---------------
* Import des modèles officiels DGI (menu Configuration ▸ Modèles EDI)
* Utilisation du champ natif « Numéro de TVA » (vat) comme IFU
  déclarant et IFU fournisseur — pas de champ supplémentaire
* Catégorisation des taxes (TVA / AIB / TVATE / PRNR / RIRF) pour une
  collecte fiable
* Retenues à la source (AIB, TVATE, PRNR, RIRF) intégrées au paiement,
  opérées sur les fournisseurs ou subies de la part des clients, au
  prorata ou en totalité en cas de paiement partiel, avec suivi du
  restant à prélever
* Assistant de préparation par période (mois / année)
* Saisie manuelle ou complément des lignes avant génération
* Contrôles de cohérence avant génération (IFU, nature, taux, champs
  obligatoires de chaque annexe)
* Suivi de l'historique des déclarations générées

Aucune dépendance Python externe : le remplissage du classeur repose
uniquement sur la bibliothèque standard.
""",
    'author': "OKE Henri",
    'website': "",
    'category': 'Accounting/Localizations',
    'version': '19.0.31.0.0',
    'license': 'LGPL-3',
    'depends': [
        'base',
        'account',
    ],
    'data': [
        'security/edi_security.xml',
        'security/ir.model.access.csv',
        'data/edi_sequence.xml',
        'views/account_tax_views.xml',
        'views/account_account_views.xml',
        'views/account_move_views.xml',
        'views/edi_template_views.xml',
        'views/edi_declaration_views.xml',
        'wizard/edi_export_wizard_views.xml',
        'wizard/account_payment_register_views.xml',
        'wizard/aib_manual_process_wizard_views.xml',
        'views/edi_menus.xml',
        'views/edi_aib_withholding_views.xml',
    ],
    'installable': True,
    'application': True,
    'auto_install': False,
}
