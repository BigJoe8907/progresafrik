# -*- coding: utf-8 -*-
{
    'name': "Reapprovisionnement pilote par les ventes",
    'summary': "Stock d'alerte, stock de securite et alertes de rupture calcules sur l'historique de vente",
    'description': """
Reapprovisionnement pilote par les ventes
=========================================

Calcule, pour chaque produit et chaque entrepot, une politique de stock a partir
de l'historique reel de la demande :

* Consommation moyenne journaliere et irregularite (ecart-type)
* Profil de demande (reguliere, erratique, intermittente, sporadique)
* Stock de securite      = Z x ecart-type x racine(delai)
* Point de commande      = consommation retenue x delai + stock de securite
* Quantite cible         = consommation retenue x (delai + couverture) + stock de securite
* Classement ABC sur le chiffre d'affaires

Alertes generees :

* Rupture probable      - reference habituellement reguliere, sans vente depuis N jours
* Dormant               - aucune vente depuis N jours
* Rotation tres faible  - trop peu de jours de vente pour justifier un stock permanent
* Hausse forte          - la demande recente accelere
* Baisse forte          - la demande recente ralentit
* A commander           - stock disponible sous le point de commande

Source de la demande, definie par entrepot
------------------------------------------
* **Point de vente** : lignes de ticket validees. Pour une superette.
* **Mouvements de stock sortants** : toutes les sorties vers un client.
* **Consommation en production** : sorties vers la production et transferts
  vers les entrepots de transformation. Pour les matieres premieres de
  boulangerie et patisserie, qui ne sont jamais vendues telles quelles et
  qu'aucune des deux autres sources ne voit.

Chaque entrepot retient sa propre source, ses categories analysees et ses
categories exclues. La societe ne fournit qu'un repli. Le reglage se fait en
une fois pour tous les entrepots depuis Inventaire > Reapprovisionnement
pilote > Source par entrepot ; le calcul le respecte ensuite sans qu'on ait a
le redire, et son assistant ne demande plus que la periode.

**Le vocabulaire suit la source.** Un magasin de matieres premieres ne vend
rien : lui annoncer « aucune vente sur la periode » est faux et fait douter
de tout le document. Les en-tetes du classeur et le detail des alertes
parlent de ventes, de sorties ou de consommation selon ce que l'entrepot
mesure reellement.

Actualisation
-------------
Le stock et les commandes en cours sont rafraichis **toutes les cinq
minutes** des qu'un premier calcul a produit des lignes : le statut « A
commander », la couverture et l'urgence restent justes sans attendre le
recalcul complet. Seules les lignes dont la valeur a change sont reecrites.
Un bouton **Tout recalculer** relance l'analyse complete de tous les
entrepots, avec la periode habituelle de la societe.

Urgence reelle
--------------
Toutes les references sous leur point de commande ne se valent pas. Une
reference qui sort tous les jours et dont le stock ne tient pas jusqu'a la
livraison manquera a coup sur ; une reference qui sort une fois par mois ne
manquera peut-etre jamais. Un score d'urgence croise le deficit de couverture
face au delai fournisseur, la regularite reelle des sorties, le poids
economique et les ruptures deja subies. Il trie le classeur, ouvre la feuille
d'analyse et remonte en tete du courriel.

Un entrepot qui ne remonte aucune demande est signale a la fin du calcul,
avec la source qui aurait vu des mouvements : c'est presque toujours une
source mal reglee sur la fiche entrepot, et l'analyse aboutit sans erreur, ce
qui rend l'oubli invisible.

Fiabilite du calcul
-------------------
* **Commandes en cours deduites** : le point de commande se compare au stock
  disponible augmente de ce qui est deja commande. Sans cela une reference
  commandee mais pas livree se fait recommander a chaque analyse.
* **Jours de rupture neutralises** : un jour sans stock enregistre zero
  vente. Ce zero n'est pas une absence de demande mais une demande empechee ;
  le compter abaisse la moyenne, donc le point de commande, donc provoque la
  rupture suivante. Le stock de fin de journee est reconstitue a rebours
  depuis le stock actuel pour reperer ces journees.
* **Profil hebdomadaire** : un coefficient par jour de semaine, calcule sur
  l'historique, applique a la demande attendue sur le delai a venir. Un
  samedi de superette n'a rien a voir avec un mardi. Les articles a
  historique trop maigre heritent du profil de l'entrepot.
* **Couverture plafonnee par la duree de vie** : couvrir plus longtemps qu'un
  produit ne se conserve fabrique de l'invendu.
* **Contraintes fournisseur** : la quantite proposee est arrondie a la
  quantite minimale de commande et au conditionnement.
* **Articles achetes uniquement** : les produits finis fabriques sur place
  n'ont pas de fournisseur et sont ecartes, leur reapprovisionnement se
  jouant sur les matieres premieres.

Les points de commande calcules peuvent etre reportes dans les regles de
reapprovisionnement natives d'Odoo, en un clic ou automatiquement.

Rapport periodique
------------------
Une action planifiee envoie aux destinataires designes l'etat du
reapprovisionnement. Le courriel tient en un **recapitulatif ecrit** : pour
chaque magasin, le montant a engager, combien de references sont vraiment
urgentes et lesquelles, celles qui sont deja a zero et celles qui ont deja
manque sur la periode — car pour ces dernieres c'est le point de commande
qu'il faut relever, pas seulement la commande du jour. Le lecteur sait a quoi
s'attendre avant d'ouvrir le fichier.

Le detail part en **classeur joint** :

* **une feuille par magasin**, une ligne par reference, avec l'ensemble des
  donnees calculees — demande observee et recente, tendance, dispersion,
  ADI et CV2, jours de rupture, delai retenu, effet jour de semaine, duree de
  vie, stock de securite, point de commande, quantite cible, disponible,
  deja commande, disponible prevu, couverture, quantite a commander,
  contraintes fournisseur, prix et montant. Classe ABC, profil de demande et
  alerte reprennent les couleurs de l'ecran. Filtres et volets figes poses,
  references a commander en tete, totaux en pied ;
* **une feuille d'analyse** : ou en est chaque magasin, quelles references
  vont manquer avant leur prochaine livraison et a quelle date, comment la
  demande evolue, et un lexique des notions employees.

Le courriel n'est pas envoye quand il n'y a
rien a commander, pour qu'il reste lu. Deux boutons permettent de verifier
sans attendre l'echeance : telecharger le classeur, ou envoyer le rapport
immediatement.

Configuration : Inventaire > Configuration > Parametres > Reapprovisionnement pilote.
""",
    'author': "OKE Henri",
    'category': 'Inventory/Inventory',
    'version': '19.0.4.0.1',
    'license': 'LGPL-3',
    'depends': ['base', 'product', 'stock', 'purchase', 'point_of_sale'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/cron_data.xml',
        'data/report_templates.xml',
        'views/stock_warehouse_views.xml',
        'views/reappro_analysis_views.xml',
        'wizard/reappro_compute_wizard_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'reappro_pos/static/src/css/reappro_pos.css',
        ],
    },
    'application': False,
    'installable': True,
}
