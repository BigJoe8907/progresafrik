# Import d'inventaire physique

Assistant Odoo permettant de charger un fichier de comptage (XLSX ou CSV) et de
générer les quantités comptées sur les emplacements d'un entrepôt.

NETPRO CONSEIL SARL — licence LGPL-3.

## Pourquoi ce module

L'import standard d'Odoo sur `stock.quant` échoue silencieusement dans deux cas
fréquents :

- la colonne est mappée sur `quantity` (« Quantité en stock »), qui est un champ
  calculé en lecture seule alimenté par les mouvements de stock ;
- la colonne est mappée sur `inventory_quantity` (« Quantité comptée »), mais le
  booléen `inventory_quantity_set` reste à faux. En interface, ce booléen est
  positionné par un `onchange` — or les `onchange` ne se déclenchent pas lors
  d'un import. La ligne n'est donc pas considérée comme comptée et l'écran
  affiche 0.

Ce module écrit les deux champs explicitement.

## Installation

1. Copier le dossier `stock_inventory_import` dans un répertoire de l'`addons_path`.
2. Vérifier la présence d'`openpyxl` sur le serveur (nécessaire uniquement pour
   les fichiers XLSX ; le CSV ne demande aucune dépendance) :
   `python3 -c "import openpyxl"`. Sinon : `pip3 install openpyxl` puis
   redémarrage du service Odoo.
3. Mettre à jour la liste des applications et installer « Import d'inventaire
   physique ».

## Utilisation

Inventaire → Opérations → Import d'inventaire.

Choisir l'entrepôt, l'emplacement par défaut et le fichier, puis Importer.
Un rapport ligne par ligne s'affiche : lignes importées, avertissements, erreurs
avec le motif exact.

Par défaut les quantités sont enregistrées comme *comptées* sans être appliquées,
ce qui permet de contrôler les écarts avant validation. L'option « Appliquer
immédiatement » génère les mouvements de stock dans la foulée.

## Format de fichier

La ligne d'en-tête est détectée automatiquement dans les 10 premières lignes de
chaque feuille — toutes les feuilles d'un classeur XLSX sont traitées. Les
libellés sont reconnus sans tenir compte des accents, de la casse, des espaces
ni des séparateurs.

| Rôle | Libellés reconnus | Obligatoire |
|---|---|---|
| Identification | REFERENCE, REF, CODE, DEFAULT_CODE, CODE ARTICLE, CODE BARRE, EAN, NOM, PRODUIT, DESIGNATION | oui |
| Quantité | COMPTAGE, QUANTITE, QTE, QTY, QUANTITY, INVENTORY_QUANTITY | oui |
| Emplacement | EMPLACEMENT, LOCATION | non |
| Lot / série | LOT, N° LOT, SERIE, SERIAL | non |

Un libellé de la forme `[REF0001] Nom du produit` est accepté : la référence est
extraite des crochets et le reste sert de nom.

Les colonnes non reconnues (unité de mesure, commentaires…) sont ignorées sans
erreur. C'est volontaire : sur `stock.quant`, l'unité de mesure est un champ
relié au produit, en lecture seule, qui ne peut pas être imposé à l'import.

Les nombres au format `1 234,56` et `1.234,56` sont interprétés correctement.

## Comportements à connaître

Une ligne à 0 est un comptage valide : elle met le stock du produit à zéro sur
l'emplacement. L'option « Ignorer les lignes à 0 » ne doit être cochée que si
les 0 de votre fichier signifient « article non compté ».

Le rapprochement des produits ignore les produits des autres sociétés, et la
comparaison des références et des noms se fait sans tenir compte de la casse.

Les numéros de ligne du rapport sont ceux du fichier d'origine, lignes vides
comprises : on retrouve directement la ligne fautive dans le tableur.

Si un produit apparaît plusieurs fois pour le même emplacement, les quantités
sont additionnées par défaut (deux feuilles de comptage sur un même article).
Décocher « Cumuler les doublons » pour que la dernière ligne lue l'emporte.

Aucun produit n'est créé. Une référence absente de la base génère une erreur
dans le rapport plutôt qu'un produit vide — c'est délibéré, la création
silencieuse de produits par l'import standard étant l'autre cause classique
d'un inventaire entièrement à 0.

Les lots inconnus sont en revanche créés à la volée. Pour un produit suivi par
lot ou série sans colonne lot renseignée, le comptage est affecté au quant sans
lot et la ligne est signalée en avertissement.

## Compatibilité

Développé pour **Odoo 19** (portage depuis la 17).

- Le rapport d'import utilise `<list>` : la balise `<tree>`, encore tolérée en
  18, est refusée en 19 et empêchait le chargement de la vue.
- Le filtre des produits stockables s'adapte seul à la bascule
  `type='product'` → `is_storable` introduite en Odoo 18.
- La précision décimale s'appelle `Product Unit` depuis la 18
  (`Product Unit of Measure` avant).
- Odoo 16 et antérieur : la syntaxe `invisible="state == 'done'"` des vues doit
  être réécrite en `attrs="{'invisible': [('state','=','done')]}"`, et
  `stock.lot` s'appelle `stock.production.lot` avant la version 16.

Champs et menus utilisés vérifiés présents sur la base de production
(`inventory_quantity`, `inventory_quantity_set`, `is_storable`,
`stock.menu_stock_warehouse_mgmt`). La lecture de fichier et le rapprochement
des colonnes sont testés hors Odoo ; l'import lui-même reste à passer sur une
base de recette avant la production.
