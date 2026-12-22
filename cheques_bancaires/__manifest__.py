# -*- coding: utf-8 -*-
{
    'name': "Cheques bancaires",
    'summary': "Registre des cheques emis et recus, selection du numero au "
               "paiement et rapprochement automatique sur le releve",
    'description': """
Cheques bancaires
=================

Trois manques du standard, traites bout en bout :

1. **Le cheque n'existe pas avant d'etre paye.** Odoo saisit un numero libre
   dans une case texte. Ici les carnets sont enregistres a leur reception, les
   cheques unitaires sont generes, et chaque numero a un etat.
2. **Le numero se retape a chaque paiement.** Ici on le choisit dans la liste
   des cheques disponibles du carnet rattache au journal.
3. **Le releve porte un numero de cheque que personne n'exploite.** Ici la
   colonne est reprise a l'import, et le rapprochement se fait sur le numero.

Cycle de vie d'un cheque
------------------------

    Disponible -> Affecte -> Emis -> Encaisse
                     |         |
                     +--> Annule / Rejete

* **Emis** : le paiement est comptabilise, le cheque est parti.
* **Encaisse** : la ligne de releve portant ce numero a ete rapprochee.
* **Rejete** : cheque impaye, revenu de la banque.

Cheques recus
-------------

Les cheques recus des clients n'ont pas de carnet : on saisit le numero, la
banque tiree et le tireur. Une methode de paiement entrante « Cheque recu »
est ajoutee sur les journaux de banque.

Rapprochement
-------------

En 19.0 un modele de rapprochement ne sait plus retrouver la piece : il ne
pose qu'une contrepartie. Le rapprochement par numero de cheque est donc fait
par ce module, sur la ligne de releve :

* bouton **Rapprocher le cheque** sur la ligne de releve ;
* tache planifiee quotidienne pour les lignes non rapprochees ;
* le rapprochement automatique n'est fait que si le montant correspond au
  centime pres. Sinon le cheque est seulement rattache, et la ligne part en
  revue manuelle.

Portage (cheques tires pour le compte d'un tiers)
-------------------------------------------------

Un carnet peut etre tire « pour le compte de » un mandant, avec un compte de
mandat (ex. 473110). Ses cheques imposent alors cette contrepartie au
paiement, et un paiement passe sur ce compte doit consommer un cheque de
portage. Le standard 19.0 ne laissant choisir la contrepartie que parmi les
comptes clients / fournisseurs, le journal peut l'ouvrir a tous les comptes
non bancaires (« Contrepartie libre sur les paiements »).

* type de cheque **barre / au porteur** porte par le carnet ;
* **decharge** du beneficiaire pour les cheques au porteur, signalee quand
  elle manque ;
* **annuler / rejeter / remplacer** : motif, PV, cheque de remplacement sur
  le meme paiement tant que le cheque n'a pas ete debite ;
* le numero choisi n'est jamais ecrase par la sequence du journal ;
* montant en lettres affiche sur le cheque.

Import de releves
-----------------

S'appuie sur **Import de releves bancaires (IA)** : la colonne « N° de cheque »
est extraite du releve (lecture locale ou moteur Claude) et reportee sur la
ligne de releve generee.
""",
    'author': "OKE Henri",
    'category': 'Accounting/Accounting',
    'version': '19.0.2.0.1',
    'license': 'LGPL-3',
    'depends': [
        'account',
        'account_accountant',
        'account_check_printing',
        'releve_bancaire_ia',
    ],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/account_payment_method_data.xml',
        'data/ir_cron_data.xml',
        'views/cheque_carnet_views.xml',
        'views/cheque_bancaire_views.xml',
        'views/account_payment_views.xml',
        'views/account_journal_views.xml',
        'views/account_bank_statement_line_views.xml',
        'wizard/cheque_annulation_wizard_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': False,
}
