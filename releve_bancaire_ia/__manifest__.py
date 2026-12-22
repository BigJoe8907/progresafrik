# -*- coding: utf-8 -*-
{
    'name': "Import de releves bancaires (IA)",
    'summary': "Importe un releve bancaire PDF ou image et le transforme en releve Odoo",
    'description': """
Import de releves bancaires par IA
==================================

Alternative gratuite et verifiable a l'OCR IAP d'Odoo
(module `account_bank_statement_extract`).

Lecture en deux etages
----------------------
1. **Lecture locale (deterministe)** : les PDF texte dont le tableau est
   structure en colonnes sont lus directement par les coordonnees de ces
   colonnes. Gratuit, instantane, exact, et **aucune donnee ne sort du
   serveur**.
2. **Moteur Claude (IA)** : scans, photos, PDF image ou banques au format
   inconnu. Le fichier est envoye a l'API Anthropic pour extraction structuree.
   Utilise uniquement quand l'etage 1 echoue ou n'est pas applicable.

Controles bloquants
-------------------
Un releve n'est jamais transforme en ecriture si les chiffres ne bouclent pas :

* chaine des soldes : `solde ligne N = solde ligne N-1 + montant signe` ;
* recoupement avec les totaux debit / credit et le solde de cloture imprimes.

Les lignes en anomalie sont signalees pour correction manuelle avant validation.

Ecran de pre-validation
-----------------------
Comptabilite > Releves bancaires > **Importer (IA)** : depot du fichier, choix
du journal, lecture, puis verification / correction ligne a ligne avant de
generer le releve bancaire Odoo.

Convention de montant : les debits sont negatifs, les credits positifs.

La colonne « N° de cheque » du releve est extraite au meme titre que le
libelle. Elle sert de cle de rapprochement au module « Cheques bancaires ».
""",
    'author': "OKE Henri",
    'category': 'Accounting/Accounting',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': [
        'base',
        'account',
    ],
    'data': [
        'security/ir.model.access.csv',
        'views/releve_import_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'external_dependencies': {
        'python': ['pdfplumber'],
    },
    'application': False,
    'installable': True,
}
