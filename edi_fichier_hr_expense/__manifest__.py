# -*- coding: utf-8 -*-
{
    'name': "Fichier EDI - Notes de frais (DGI Bénin)",
    'summary': "Intègre les notes de frais Odoo dans le module "
               "Fichier EDI : TVA et AIB 3 % retenue au paiement",
    'description': """
Module pont entre ``edi_fichier`` et ``hr_expense``.

Permet de traiter les notes de frais comme source pour les annexes
EDI de la DGI Bénin :

* Ajoute sur la note de frais (``hr.expense``) le champ « Taxe AIB au
  paiement », pré-rempli à partir de la fiche du vrai fournisseur.
* Détecte automatiquement les notes de frais à retenir lors de
  l'enregistrement du paiement (remboursement employé), via le même
  mécanisme de write-off que pour les factures fournisseurs.
* À la génération de l'annexe AIB, les retenues sur dépenses
  apparaissent à la date du remboursement, avec le vrai fournisseur
  (taxi, restaurant, prestataire) et non l'employé.

Aucune modification de comportement sur les notes de frais qui ne
portent pas de taxe AIB — l'extension est inerte tant que les
champs ne sont pas renseignés.
""",
    'author': "OKE Henri",
    'website': "",
    'category': 'Accounting/Localizations',
    'version': '19.0.2.0.0',
    'license': 'LGPL-3',
    'depends': [
        'edi_fichier',
        'hr_expense',
    ],
    'data': [
        'views/hr_expense_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
