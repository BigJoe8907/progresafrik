# -*- coding: utf-8 -*-
{
    'name': "Reapprovisionnement et rentabilite",
    'summary': "Croise l'urgence de reapprovisionnement avec la marge de "
               "l'article pour dire ce qu'il faut commander, et ce qu'il vaut "
               "mieux ne plus commander",
    'description': """
Reapprovisionnement et rentabilite
==================================

Un article peut etre urgent et ne pas meriter d'etre commande. Le
reapprovisionnement seul dit *ce qui va manquer* ; la marge seule dit *ce qui
rapporte*. Aucun des deux ne repond a la vraie question : **faut-il engager
cette tresorerie ?**

Ce module relie les deux analyses sur l'article et rend un verdict par ligne.

Les quatre verdicts
-------------------
* **Commander** — la marge tient le seuil, la rupture approche. Rien a
  arbitrer.
* **Commander, marge a renegocier** — l'article est sous le seuil de marge
  mais pese lourd (classe A ou B). On ne coupe pas un produit d'appel : il
  fait entrer le client. En revanche le prix d'achat doit etre renegocie, ou
  le prix de vente revu, et la ligne remonte dans une liste dediee.
* **Ne pas reapprovisionner** — sous le seuil de marge et faible poids
  economique. La reference occupe de la tresorerie et de la place sans rien
  rapporter. Le montant qu'on economise est chiffre.
* **Corriger la fiche avant de commander** — cout absent ou superieur au prix
  de vente. Sans cout fiable, aucune decision de rentabilite n'a de sens : ce
  n'est pas un article a arbitrer, c'est une fiche a reparer.

Ce que la rupture coute vraiment
--------------------------------
Chaque ligne porte la **marge perdue par jour de rupture** : la consommation
journaliere multipliee par la marge unitaire. C'est le seul chiffre qui permet
de comparer deux urgences entre elles. Une rupture a 12 000 F par jour passe
avant une rupture a 400 F par jour, quelle que soit la quantite manquante.

En regard, la **marge attendue** de la commande et la **tresorerie a engager**
disent ce que l'operation rapporte.

Ou ca se voit
-------------
* Colonnes **Verdict**, **Motif**, taux de marque, marge attendue, marge
  perdue par jour et tresorerie economisee dans chaque feuille magasin ;
* une feuille **Arbitrage** dans le classeur : ce qu'on cesse de
  reapprovisionner et ce que cela libere, les marges a renegocier, les fiches
  a corriger, et le classement des ruptures par cout journalier ;
* le recapitulatif du courriel indique quelle part du montant a engager porte
  sur des articles sous le seuil de marge ;
* filtres **Verdict** et **Sous le seuil de marge** dans l'analyse.

Le seuil de marge est celui de l'analyse des marges (25 % par defaut) : une
seule valeur pour toute la maison.

Menu unifie et export a la demande
-----------------------------------
La marge et la rentabilite se consultent desormais depuis le meme menu que
le reapprovisionnement : **Inventaire > Reapprovisionnement pilote > Marge
et rentabilite**.

Le menu **Exporter le rapport** ouvre un assistant qui filtre, au choix, sur
l'urgence, la classe ABC, l'entrepot et la categorie — chaque filtre est
facultatif. Le classeur produit reprend, pour chaque magasin retenu, une
feuille nommee d'apres le magasin avec le detail des references filtrees,
plus une feuille **Marge et rentabilite** avec la situation de marge de ces
memes articles.

Ce module s'installe de lui-meme des que le reapprovisionnement pilote et
l'analyse des marges sont tous deux presents.
""",
    'author': "OKE Henri",
    'category': 'Inventory/Inventory',
    'version': '19.0.2.0.0',
    'license': 'LGPL-3',
    'depends': ['reappro_pos', 'marge_produits'],
    'data': [
        'security/ir.model.access.csv',
        'data/report_templates.xml',
        'views/reappro_analysis_views.xml',
        'views/res_config_settings_views.xml',
        'wizard/reappro_export_wizard_views.xml',
        'views/menus.xml',
    ],
    'application': False,
    'installable': True,
    'auto_install': True,
}
