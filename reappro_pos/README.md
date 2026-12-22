# Reapprovisionnement pilote par les ventes (`reappro_pos`)

Calcule, produit par produit et entrepot par entrepot, un **stock de securite**, un
**point de commande** et une **quantite cible** deduits de l'historique reel de la
demande, puis signale les references qui demandent une action.

Odoo 19 - societe cible : SOPAI.

---

## Le raisonnement

Prenons un produit qui se vend a 36 unites par jour, avec un fournisseur qui livre
en 3 jours.

1. Entre la commande et la livraison, il s'en vendra environ `36 x 3 = 110`.
2. Commander a zero, c'est donc 3 jours de rayon vide. Il faut commander quand il
   en reste 110.
3. Sauf que certains jours il s'en vend 85 et non 36. On ajoute un matelas
   proportionnel a cette irregularite : le **stock de securite**.
4. `110 + 43 = 153` : c'est le **point de commande**.
5. On commande de quoi tenir jusqu'a la commande suivante, matelas compris :
   la **quantite cible**.

```
stock de securite = Z x ecart-type journalier x racine(delai)
point de commande = consommation retenue x delai + stock de securite
quantite cible    = consommation retenue x (delai + couverture) + stock de securite
```

La **consommation retenue** est la plus elevee entre la moyenne de la periode et
celle de la fenetre recente : une reference dont les ventes accelerent ne doit pas
etre dotee sur sa moyenne passee.

L'ecart-type est calcule sur **tous les jours calendaires de la periode, jours sans
vente inclus**. C'est la base correcte pour un point de commande, qui doit couvrir
la demande d'une journee quelconque.

## Profil de demande

Classification Syntetos-Boylan, a partir de deux indicateurs :

* **ADI** - nombre moyen de jours entre deux ventes
* **CV2** - carre du coefficient de variation des jours ou le produit s'est vendu

| Profil | ADI | CV2 | Conduite a tenir |
|---|---|---|---|
| Reguliere | < 1,32 | < 0,49 | Point de commande fiable, reappro automatisable |
| Erratique | < 1,32 | >= 0,49 | Vendue souvent, en volumes variables : stock de securite eleve |
| Intermittente | >= 1,32 | < 0,49 | Vendue par intervalles : seuil bas |
| Sporadique | >= 1,32 | >= 0,49 | Imprevisible : commander a la demande, ne pas stocker |

## Alertes

Evaluees dans cet ordre, la premiere qui matche l'emporte.

| Alerte | Declencheur | Pourquoi |
|---|---|---|
| Rupture probable | presence >= seuil et 7 <= jours sans vente < 30 | Une coupure nette sur une reference reguliere traduit un rayon vide, pas une baisse de demande |
| Dormant | jours sans vente >= 30 | Stock immobilise a arbitrer |
| Rotation tres faible | moins de 10 jours de vente | Ne justifie pas un stock permanent |
| Hausse forte | tendance >= 1,5 | Relever les seuils |
| Baisse forte | tendance <= 0,5 | Risque de sur-stock |
| Aucune vente | rien sur la periode | Reference a arbitrer |

Le statut **A commander** est independant des alertes : il compare simplement le
stock disponible au point de commande.

## Source de la demande

Au choix dans les parametres :

* **Ventes au point de vente** - lignes de ticket des sessions rattachees a
  l'entrepot analyse, etats `paid`, `done`, `invoiced`. Fournit aussi le chiffre
  d'affaires, donc le classement ABC.
* **Mouvements de stock sortants** - toute sortie vers un emplacement client, les
  retours etant comptes en negatif. Couvre POS, ventes et livraisons. La valeur des
  ventes est alors estimee au prix de vente courant.

Les journees sont decoupees dans le fuseau de l'utilisateur qui lance le calcul :
une vente de 23h30 compte sur sa journee commerciale. La fenetre SQL est elargie
d'un jour de chaque cote pour absorber ce decalage.

Seuls les produits **stockables** sont retenus.

## Installation

```bash
git checkout test
```

Puis, dans Odoo : Applications > Mettre a jour la liste des applications >
rechercher « Reapprovisionnement pilote » > Installer.

Droits a accorder : *Reapprovisionnement pilote > Gestionnaire* pour lancer les
calculs, *Consultation* pour la lecture seule.

## Utilisation

1. **Inventaire > Configuration > Parametres > Reapprovisionnement pilote** -
   regler au minimum le delai fournisseur et le coefficient de service.
2. **Inventaire > Reapprovisionnement pilote > Calculer l'analyse** - choisir la
   periode et les entrepots, lancer.
3. **Alertes** - a consulter chaque jour, en commencant par les ruptures probables.
4. **A commander** - la liste de commande, avec les quantites.
5. **Analyse complete** - le detail par reference, avec filtres et regroupements.

## Passer commande

Deux chemins, au choix.

**Directement depuis la liste.** Selectionner les lignes puis *Creer les demandes
de prix*. Le module cree une demande de prix **en brouillon par fournisseur et par
entrepot**, avec les quantites a commander, le prix de la fiche fournisseur a titre
indicatif et une date d'arrivee calculee sur le delai retenu. Rien n'est confirme :
l'acheteur relit et valide lui-meme.

Les references sans fournisseur sur la fiche produit sont laissees de cote et
comptees dans le message de fin, plutot que de bloquer tout le lot. Le filtre
*Sans fournisseur* les isole pour completer les fiches.

Une reference deja portee par une demande de prix **en brouillon ou envoyee** chez
le meme fournisseur est ignoree, et comptee elle aussi dans le message. Sans ce
garde-fou, un second clic doublerait la commande.

Le regroupement *Fournisseur* permet de preparer commande par commande.

**Par les regles natives.** Le bouton *Reporter dans les regles de reappro* recopie
le point de commande et la quantite cible dans les regles d'Odoo
(`stock.warehouse.orderpoint`), qui prennent alors le relais pour generer les
reapprovisionnements depuis *Inventaire > Operations > Reapprovisionnement*.

Une reference peut etre sortie du pilotage via la case **Exclue du pilotage** : elle
reste calculee mais ne remonte plus ni dans les alertes ni dans les regles. Ce
marquage est conserve d'un calcul a l'autre.

## A quelle frequence calculer

L'analyse est **stockee** : une fois calculee, elle reste consultable sans rien
relancer. La periode du calcul est la profondeur d'historique retenue pour mesurer
la consommation, pas un filtre d'affichage.

Deux rythmes differents, parce que les donnees ne bougent pas a la meme vitesse :

* **La consommation bouge lentement.** Un recalcul complet par semaine suffit :
  cocher *Recalcul automatique hebdomadaire*, la tache planifiee
  `Reapprovisionnement - Recalcul de l'analyse` repasse sur tous les entrepots.
* **Le stock bouge en permanence.** La tache `Reapprovisionnement - Actualisation
  du stock` rafraichit chaque jour la seule photographie du stock, ce qui garde le
  statut *A commander* juste entre deux recalculs. Le bouton *Actualiser le stock*
  fait la meme chose a la demande.

Le passage par l'assistant *Calculer l'analyse* n'est donc necessaire que pour un
premier calcul, ou pour etudier une periode particuliere.

## Automatisation

* Case *Reporter dans les regles de reapprovisionnement* : synchronise les regles a
  chaque calcul.
* Case *Recalcul automatique hebdomadaire* : active les deux taches planifiees
  ci-dessus pour la societe.

## Ecarter des categories

Le champ *Categories exclues de l'analyse* des parametres retire des categories
entieres, sous-categories comprises. C'est le reglage a utiliser pour les **produits
finis fabriques sur place** : boulangerie, patisserie, panifications. Leur point de
commande n'a pas de sens, puisqu'ils sont produits a la demande ; ce qu'il faut
piloter, ce sont leurs matieres premieres.

Les lignes d'analyse deja calculees dans une categorie devenue exclue sont
supprimees au calcul suivant, et non remises a zero : les garder laisserait croire
que la reference ne se vend plus.

## Parametres

Tous portes par `res.company`, prefixe `reappro_`.

| Champ | Defaut | Role |
|---|---|---|
| `reappro_source` | pos | Source de la demande |
| `reappro_period_days` | 90 | Profondeur d'historique |
| `reappro_lead_days` | 3 | Delai fournisseur par defaut |
| `reappro_use_supplier_delay` | vrai | Le delai de la fiche fournisseur prime |
| `reappro_service_z` | 1,65 | Niveau de service (1,65 = 95 %) |
| `reappro_cover_days` | 7 | Couverture entre deux commandes |
| `reappro_recent_days` | 30 | Fenetre de tendance |
| `reappro_rupture_days` | 7 | Seuil de rupture probable |
| `reappro_presence_min` | 0,4 | Presence minimale pour tester la rupture |
| `reappro_dormant_days` | 30 | Seuil de dormance |
| `reappro_low_rotation_days` | 10 | Seuil de rotation tres faible |
| `reappro_trend_up` / `_down` | 1,5 / 0,5 | Seuils de tendance |
| `reappro_adi_max` / `reappro_cv2_max` | 1,32 / 0,49 | Seuils de profil de demande |

## Points d'attention

* **Le delai fournisseur est le parametre le plus sensible.** Renseigner les delais
  reels sur les fiches fournisseurs vaut mieux que le defaut global.
* **Les produits fabriques** (boulangerie, patisserie) apparaissent dans l'analyse
  mais leur point de commande a peu de sens : leur reappro se pilote sur les
  matieres premieres. Le champ *Achete / revendu* et le filtre du meme nom permettent
  de les ecarter.
* **Les stocks negatifs** faussent le statut A commander. Ils signalent des sorties
  non couvertes par des entrees et meritent d'etre corriges avant d'automatiser.
* Les quantites sont exprimees dans l'unite de mesure du produit.

## Validation

Les fonctions de calcul ont ete confrontees a une analyse independante menee sous
tableur sur les ventes POS SOPAI du 20/03/2026 au 26/07/2026 (129 jours, 1 020
references, 461 487 unites). Resultats identiques, par exemple :

| Reference | Conso/jour | Ecart-type | Securite | Point de commande | Cible |
|---|---|---|---|---|---|
| YAOURT DOLAIT SACHET 200ML | 36,50 | 14,95 | 43 | 153 | 408 |
| MICRO BEURRE | 47,43 | 20,40 | 59 | 223 | 605 |
| CHOCOLAT PLUS | 6,20 | 7,06 | 21 | 40 | 84 |

## Structure

```
reappro_pos/
├── models/
│   ├── res_company.py            parametres de la politique
│   ├── res_config_settings.py    exposition dans les parametres Inventaire
│   └── reappro_analysis.py       collecte, statistiques, alertes, orderpoints
├── wizard/
│   └── reappro_compute_wizard.py lancement du calcul
├── security/                     groupes, droits, regle multi-societe
├── data/cron_data.xml            recalcul hebdomadaire
└── views/                        listes, formulaire, recherche, pivot, menus
```
