# -*- coding: utf-8 -*-
{
    'name': "Remise en brouillon en lot des écritures comptables",
    'summary': "Action multi-enregistrement pour repasser plusieurs "
               "pièces comptables en brouillon en un clic",
    'description': """
Remise en brouillon en lot des écritures comptables
====================================================

Ajoute une action « Remettre en brouillon (en lot) » dans le menu
Actions de la liste des écritures comptables (Comptabilité ▸
Comptabilité ▸ Écritures comptables).

Sélectionnez plusieurs écritures dans la liste, ouvrez le menu
Actions, choisissez « Remettre en brouillon (en lot) ». Le module :

* parcourt chaque écriture sélectionnée,
* appelle l'action standard d'Odoo ``button_draft`` sur les écritures
  qui le permettent,
* ignore proprement celles qui ne le peuvent pas (séquence hashée,
  période verrouillée, déjà en brouillon, déjà annulée…),
* affiche en fin de traitement un compte rendu : combien d'écritures
  repassées en brouillon, combien ignorées et pour quel motif.

Aucune protection native d'Odoo n'est contournée : si une écriture
est protégée par le hash de journal ou par un verrou de période,
elle reste protégée et le module le rapporte clairement.
""",
    'author': "OKE Henri",
    'website': "",
    'category': 'Accounting/Accounting',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': [
        'account',
    ],
    'data': [
        'data/account_move_actions.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
