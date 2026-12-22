# -*- coding: utf-8 -*-
{
    'name': "Bilan & Compte de Résultat Netpro",
    'summary': "Sort le Bilan (SYSCOHADA) et le Compte de Résultat (SYSCOHADA) "
               "natifs au format Sage SOPAI (rubriques réglementaires + "
               "colonnes N / N-1) via les boutons PDF et Excel.",
    'description': """
Bilan & Compte de Résultat — format Sage
========================================

Se branche sur les rapports **Bilan (SYSCOHADA)** et **Compte de Résultat
(SYSCOHADA)** natifs d'Odoo Enterprise. Dès qu'on clique sur **PDF** ou
**Excel**, la sortie adopte la présentation Sage SOPAI :

* on conserve la **structure réglementaire SYSCOHADA** (rubriques, Note,
  colonnes Brut / Amort.-Dépréc. / Net pour le bilan, Montant pour le
  résultat) telle que calculée par le moteur natif ;
* la **comparaison** (période N-1) est prise en charge : on n'ajoute que la
  colonne **Net** de l'exercice précédent (présentation SYSCOHADA) ;
* habillage Sage : titre encadré, société, période, PAGE, « Edité le »,
  répété à chaque page ; bilan en paysage, compte de résultat en portrait.

Aucun nouveau menu : on utilise les rapports habituels. Les filtres
(période, comparaison, journaux, société) sont respectés.
""",
    'author': "Netpro",
    'category': 'Accounting/Accounting',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['account_reports', 'l10n_syscohada_reports'],
    'data': [
        'report/financial_sage_templates.xml',
    ],
    'installable': True,
    'application': False,
}
