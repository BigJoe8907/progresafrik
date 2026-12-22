# -*- coding: utf-8 -*-
{
    'name': "FEC - Fichier des Écritures Comptables (SYSCOHADA)",
    'summary': "Export et import du Fichier des Écritures Comptables (FEC) "
               "au format SYSCOHADA / OHADA",
    'description': """
Module FEC pour Odoo 19 Enterprise
==================================

Ce module permet :

* L'**export** des écritures comptables Odoo au format FEC normalisé
  (18 colonnes, séparateur ``;``, encodage UTF-8 BOM)
* L'**import** d'un fichier FEC externe pour générer automatiquement
  les écritures comptables Odoo (``account.move`` / ``account.move.line``)

Fonctionnalités d'import :

* Détection automatique du séparateur et de l'encodage
* Aperçu et contrôles avant import (équilibre par pièce, comptes manquants,
  journaux manquants)
* Création automatique des comptes manquants avec mapping intelligent
  par classe SYSCOHADA
* Création automatique des partenaires (clients/fournisseurs) à partir
  des comptes auxiliaires
* Historique complet des imports avec possibilité d'annulation
* Conservation de la traçabilité (numéro d'écriture et référence pièce
  d'origine)

Plan comptable cible : SYSCOHADA révisé (OHADA).
    """,
    'author': "SOPAI / Custom",
    'website': "https://www.example.com",
    'category': 'Accounting/Accounting',
    'version': '19.0.1.9.0',
    'license': 'LGPL-3',
    'depends': [
        'account',
        'mail',
        'base',
    ],
    'external_dependencies': {
        'python': ['openpyxl'],
    },
    'data': [
        'security/fec_security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'wizards/fec_export_wizard_views.xml',
        'wizards/fec_import_wizard_views.xml',
        'wizards/fec_balance_export_wizard_views.xml',
        'reports/fec_balance_report.xml',
        'views/fec_import_log_views.xml',
        'views/account_move_views.xml',
        'views/menu.xml',
    ],
    'images': ['static/description/icon.png'],
    'installable': True,
    'application': False,
    'auto_install': False,
}
