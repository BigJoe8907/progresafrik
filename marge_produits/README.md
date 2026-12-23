# Analyse des marges et de la rentabilite produit (`marge_produits`)

Calcule, article par article, la marge brute unitaire et le taux de marque, les
confronte a un seuil minimal, et signale les articles mal parametres ou qui
immobilisent de la tresorerie sans contrepartie.

Odoo 19 - societe cible : SOPAI.

---

## Ce que le module repond

| Question de gestion | Ou regarder |
|---|---|
| Quels produits detruisent ma marge ? | Menu *Marges insuffisantes*, tri par taux croissant |
| Quels produits immobilisent ma tresorerie ? | Menu *Tresorerie immobilisee*, tri par valeur de stock |
| Quels produits generent le plus de resultat ? | Menu *Contribution au resultat*, tri par marge degagee |
| Quels articles augmenter, arreter, repositionner ? | Colonne *Orientation* |
| Quels articles sont mal parametres ? | Menu *Anomalies a corriger* |
| Les stocks sont-ils coherents avec les ventes ? | Colonne *Couverture (jours)* |

## Methode de calcul

```
Marge brute unitaire = Prix de vente HT - Cout unitaire
Taux de marque       = Marge brute unitaire / Prix de vente HT x 100
```

Le taux de marque rapporte la marge au **prix de vente**, et non au cout : c'est
l'indicateur retenu comme seuil de gestion.

### Le prix de vente hors taxes

Deux prix sont calcules pour chaque article.

**Prix catalogue HT.** Le prix de la fiche produit, retraite des taxes incluses.
Chez SOPAI la TVA 18 % est parametree comme *incluse dans le prix* : la fiche
porte donc un prix TTC, et l'utiliser tel quel surestimerait le taux de marque de
plusieurs points. Un article a 300 F affiche vaut 254,24 F hors taxes.

**Prix reellement pratique.** Le chiffre d'affaires hors taxes de la periode
divise par les quantites vendues, tel qu'il ressort des tickets de caisse ou des
commandes de vente. Il tient compte des remises accordees.

Le parametre *Base du taux de marque* decide lequel des deux pilote le seuil et
le code couleur. Le prix reellement pratique est retenu par defaut : c'est la
marge effectivement realisee. Les deux taux restent affiches cote a cote, leur
ecart revele les remises consenties.

### La source des ventes

| Source | Ce qui est compte |
|---|---|
| Automatique (defaut) | Les tickets de caisse s'il y en a sur la periode, sinon les commandes de vente |
| Point de vente | Tickets de caisse valides |
| Commandes de vente | Commandes confirmees, a la date de commande, quantites commandees |
| Les deux | La somme, sans compter deux fois une commande reglee en caisse |

Les commandes de vente sont ramenees a l'unite de l'article et a la devise de la
societe. Devis, commandes annulees et acomptes sont ignores.

### Le cout

Le cout unitaire est celui valorise dans Odoo — `standard_price` — soit le cout
moyen pondere ou le cout standard selon la methode de la categorie du produit.
Chez SOPAI la plupart des categories sont en cout moyen pondere : le cout suit
donc les receptions, frais incorpores a la valorisation compris.

**Un article sans cout n'est jamais credite d'une marge de 100 %.** Il est
classe *Calcul impossible*, affiche en gris, et remonte dans les anomalies.

## Code couleur

| Couleur | Situation | Regle |
|---|---|---|
| Rouge | Sous le seuil | Taux < seuil minimal (25 % par defaut) |
| Orange | Zone de vigilance | Seuil <= taux <= haut de zone (27 % par defaut) |
| Vert | Au-dessus du seuil | Taux > haut de zone |
| Gris | Calcul impossible | Cout absent ou prix de vente nul |

La liste est triee par defaut du taux le plus faible au plus eleve.

## Anomalies detectees

Evaluees dans cet ordre, la premiere l'emporte.

| Anomalie | Declencheur | Pourquoi c'est bloquant |
|---|---|---|
| Cout absent | Cout <= 0 | Rend tout calcul de marge impossible |
| Stock negatif | Stock < 0 | Sorties non couvertes par des entrees, valorisation faussee |
| Vendu a perte | Cout >= prix de vente | Souvent une erreur d'unite d'achat plutot qu'une vraie perte |
| Stock dormant | En stock, aucune vente sur la periode | Tresorerie immobilisee sans contrepartie |
| Couverture excessive | Stock > N jours de vente | Sur-stockage au regard des ventes reelles |

## Orientation proposee

Le module croise la situation de marge et le poids commercial (classe ABC sur le
chiffre d'affaires) pour proposer une conduite a tenir.

| Orientation | Quand |
|---|---|
| Corriger le parametrage | Calcul impossible, cout absent ou stock negatif |
| Augmenter le prix | Sous le seuil, mais volume important (classe A ou B) |
| Arreter ou solder | Sous le seuil et volume faible (classe C) |
| Mettre en avant | Au-dessus du seuil et volume important |
| Repositionner | Marge correcte mais stock dormant ou couverture excessive |
| Conserver en l'etat | Aucun signal particulier |

## Perimetre

Sont analyses les articles **stockables** qui, sur la periode :

* se sont vendus, en caisse ou par commande de vente, **ou**
* restent en stock sans s'etre vendus.

Le second cas est volontaire : ce sont precisement les articles qui immobilisent
de la tresorerie sans contrepartie. Un article ni vendu ni en stock sort du
perimetre et sa ligne est supprimee au calcul suivant.

## Parametres

Ventes > Configuration > Parametres, bloc *Analyse des marges*.

| Parametre | Defaut | Role |
|---|---|---|
| Source des ventes | Automatique | Caisse, commandes de vente, ou les deux |
| Taux de marque minimal | 25 % | Seuil du rouge |
| Haut de la zone de vigilance | 27 % | Limite du orange |
| Base du taux de marque | Prix pratique | Prix pratique ou prix catalogue |
| Periode analysee | 90 jours | Volumes, prix pratique et couverture |
| Seuil de stock dormant | 90 jours | Sans vente au-dela, le stock est juge dormant |
| Couverture excessive | 60 jours | Au-dela, le stock est juge disproportionne |
| Recalcul automatique hebdomadaire | Desactive | Tache planifiee |

## Utilisation

1. Regler les seuils : **Ventes > Configuration > Parametres**, bloc
   *Analyse des marges*. Ils valent pour toute la societe.
2. **Ventes > Marges et rentabilite > Calculer l'analyse**, choisir la source des
   ventes et la periode.
3. Consulter les cinq ecrans : marges insuffisantes, anomalies, tresorerie
   immobilisee, contribution au resultat, analyse complete.

## Limites

* **Les anomalies de parametrage faussent les totaux.** Un article dont le cout
  est errone — achete au carton et vendu a l'unite, par exemple — affiche une
  marge massivement negative qui contamine tous les cumuls. Traiter le menu
  *Anomalies a corriger* avant d'exploiter les agregats.
* **Le cout retenu est le cout courant**, pas le cout historique de chaque vente.
  La marge de la periode est donc valorisee aux conditions d'achat du jour.
* **Seules les taxes en pourcentage incluses dans le prix sont retraitees.** Une
  taxe a montant fixe incluse dans le prix ne serait pas deduite.
* **Les retours et avoirs sur commande de vente ne sont pas deduits.** La commande
  compte pour ses quantites commandees, livrees ou non.
* **En automatique, un seul ticket sur la periode suffit a retenir la caisse.** Une
  societe qui vend par les deux canaux doit choisir *Point de vente et commandes
  de vente*.

## Structure

```
marge_produits/
├── models/
│   ├── res_company.py            seuils et parametres
│   ├── res_config_settings.py    exposition dans les parametres Inventaire
│   └── marge_analysis.py         collecte, marges, anomalies, orientations
├── wizard/                       lancement du calcul
├── security/                     groupes, droits, regle multi-societe
├── data/cron_data.xml            recalcul hebdomadaire
├── static/src/css/               code couleur des badges
└── views/                        listes, formulaire, recherche, pivot, graphique
```
