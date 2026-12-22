# -*- coding: utf-8 -*-
{
    'name': "Scan des factures fournisseurs et des depenses (IA)",
    'summary': "Lit une facture ou un justificatif (PDF, photo) et remplit "
               "la facture fournisseur ou la note de frais : fournisseur, "
               "lignes, comptes, taxes et controles",
    'description': """
Scan des factures fournisseurs et des depenses par IA
=====================================================

Alternative a l'OCR IAP d'Odoo (``account_invoice_extract``,
``hr_expense_extract``), adaptee a la comptabilite SYSCOHADA et a la
fiscalite beninoise.

Le document (PDF ou image) est lu par l'API Claude (Anthropic), qui renvoie
une extraction structuree. Le module en deduit :

* le fournisseur : retrouve par IFU, e-mail ou nom, sinon cree avec les
  informations lues (adresse, IFU, RCCM, telephone, e-mail, banque) ;
* l'en-tete : numero, dates, devise, reference de commande ;
* les lignes, avec pour chacune un compte propose dans l'ordre : regle du
  comptable, compte habituel du fournisseur, proposition de l'IA choisie dans
  le plan comptable de la societe, compte par defaut du journal ;
* les taxes : la TVA et l'AIB imprimees sont rapprochees des taxes d'achat
  d'Odoo (taux, categorie EDI, variante immobilisation, prix TTC ou HT).

Les corrections du comptable sur une facture scannee (compte, taxes) donnent,
a la validation, des regles proposees qui s'appliquent une fois validees.

Une pile de factures ou de recus scannee en un seul PDF est decoupee : un
brouillon par document.

Tableau de bord : chaque lecture est journalisee (resultat, jetons, cout
estime) et analysee par mois, societe, fournisseur.

Verification DGI (Benin) : une facture normalisee (code MECeF et NIM) est
verifiee sur la plateforme SyGMEF de la DGI ; tant que la DGI ne l'a pas
confirmee, elle ne peut pas etre validee (note de frais : approuvee), sauf
derogation d'un responsable.

Controles
---------

Chaque document lu porte un rapport : totaux HT, taxes et TTC compares a la
facture, taxe imprimee sans equivalent dans Odoo, IFU absent, facture non
normalisee (code MECeF), facture introuvable ou en ecart a la DGI, doublon, date anormale, RIB different de celui
connu du fournisseur, document peu lisible.

Points d'entree
---------------

* Factures fournisseurs : bouton **Scanner (IA)** dans la liste (depot de
  fichiers) et dans le formulaire (lecture de la piece jointe).
* Notes de frais : memes boutons dans la liste et le formulaire.
* Documents : actions **Scanner : facture fournisseur (IA)** et
  **Scanner : note de frais (IA)**.
* E-mail : les factures PDF envoyees a l'adresse d'un journal d'achat et les
  justificatifs envoyes a l'adresse des notes de frais sont lus
  automatiquement, en tache de fond.

Un fichier seul est lu immediatement ; plusieurs fichiers sont lus en tache de
fond.
""",
    'author': "OKE Henri",
    'category': 'Accounting/Accounting',
    'version': '19.0.1.5.0',
    'license': 'LGPL-3',
    'depends': [
        'account',
        'hr_expense',
        'documents',
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/ir_rule.xml',
        'data/ir_config_parameter.xml',
        'data/ir_cron.xml',
        'wizard/scan_ia_wizard_views.xml',
        'views/facture_scan_regle_views.xml',
        'views/facture_scan_lecture_views.xml',
        'views/account_move_views.xml',
        'views/hr_expense_views.xml',
        'views/res_config_settings_views.xml',
        'data/documents_actions.xml',
        'views/menus.xml',
    ],
    'external_dependencies': {
        'python': ['anthropic'],
    },
    'application': False,
    'installable': True,
}
