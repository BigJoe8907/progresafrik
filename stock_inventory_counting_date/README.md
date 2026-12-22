<div align="center">

<img src="static/description/icon.png" alt="Logo du module" width="140"/>

# Inventaire physique – Date de comptage à l'import

**Respecter la date réelle de comptage lors de l'import d'un inventaire physique, au lieu de forcer la date du jour sur les mouvements de stock (et donc sur la valorisation comptable).**

![Odoo](https://img.shields.io/badge/Odoo-19.0-714B9C?style=for-the-badge&logo=odoo&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)
![XML](https://img.shields.io/badge/XML-005FAD?style=for-the-badge&logo=xml&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)
![Licence](https://img.shields.io/badge/Licence-LGPL--3-3DA639?style=for-the-badge)

</div>

---

## 🧩 Le problème

Lors de l'import d'un inventaire physique dans Odoo
(**Inventaire physique → ⚙ Actions → Importer des enregistrements**), Odoo date
**systématiquement les mouvements de stock à la date du jour**, quelle que soit
la date présente sur la feuille d'import.

En effet :

- Le champ standard `Planifié` (`inventory_date`) correspond à la **date du
  prochain comptage prévu**, et non à la date des écritures.
- À l'import, Odoo écrase ce champ avec la date du jour.
- À l'application (« Appliquer » / « Appliquer à tout »), le seul moyen natif de
  dater les mouvements est le champ `Date de comptage` du wizard, qui vaut
  `maintenant()` par défaut et s'applique **en bloc** à toutes les lignes.

Conséquence : impossible de **reporter, ligne par ligne, la date inscrite sur le
fichier d'import** vers les mouvements de stock et la valorisation comptable.

## ✅ La solution

Ce module ajoute un champ **« Date de comptage »** sur les ajustements
d'inventaire (`stock.quant`) :

- **Reprise automatique de la date du fichier d'import** : la date « Planifié »
  (`inventory_date`) présente dans le fichier est automatiquement utilisée comme
  date de comptage, **sans manipulation supplémentaire**. (Odoo écrase pourtant
  cette date par la date du jour à l'import : le module la capture juste avant.)
- **Importable colonne par colonne** : une colonne « Date de comptage » explicite
  reste possible et **prioritaire** si elle est renseignée.
- Lorsqu'elle est renseignée, les mouvements de stock générés à l'application de
  l'inventaire sont **datés à cette date** — ce qui pilote également la **date de
  valorisation comptable** — au lieu de la date du jour.
- Les lignes **sans** date de comptage conservent le comportement standard
  d'Odoo (date du wizard, sinon date du jour).
- Lorsque plusieurs dates différentes sont présentes, les lignes sont
  **regroupées par date** et chaque groupe est daté correctement.

> La reprise automatique est limitée au **contexte d'import** (`import_file`) :
> modifier manuellement la date « Planifié » dans l'interface pour programmer un
> futur comptage **ne déclenche pas** ce report.

## 🚀 Installation

1. Copier le dossier `stock_inventory_counting_date` dans le répertoire des
   addons de votre instance Odoo.
2. Activer le **mode développeur**, puis **Mettre à jour la liste des
   applications**.
3. Installer le module **« Inventaire physique – Date de comptage à
   l'import »**.

## 📋 Utilisation

1. Ouvrir **Inventaire → Inventaire physique**.
2. Cliquer sur **⚙ Actions → Importer des enregistrements**.
3. Dans votre fichier, ajouter une colonne **Date de comptage** (format
   `AAAA-MM-JJ`, ex. `2026-05-15`) et la mapper au champ correspondant.
4. Importer, puis cliquer sur **Appliquer à tout**.

➡️ Les mouvements de stock seront datés à la date de comptage de chaque ligne.

## ⚙️ Détails techniques

| Élément | Description |
| --- | --- |
| Modèle étendu | `stock.quant` |
| Nouveau champ | `inventory_counting_date` (`Date`) — *« Date de comptage »* |
| Méthode surchargée | `create()` / `write()` — reprise auto de `inventory_date` à l'import |
| Méthode surchargée | `_apply_inventory()` — datation des mouvements par date de comptage |
| Méthode surchargée | `_get_inventory_fields_write()` — autorisation du champ en mode inventaire |
| Vue héritée | `stock.view_stock_quant_tree_inventory_editable` |
| Dépendances | `stock` |

> **Priorité** : si une ligne possède une date de comptage, celle-ci l'emporte
> sur la date saisie dans le wizard « Appliquer à tout ». Ce comportement est
> volontaire afin de contourner la date du jour appliquée par défaut.

## 🛠️ Technologies utilisées

- **Odoo 19.0** — framework ERP
- **Python 3** — logique métier (ORM, surcharges de modèles)
- **XML** — héritage des vues
- **PostgreSQL** — persistance des données

## 👤 Auteur

**Jocha 🦉 - NetPro** — [https://www.ncbenin.com/](https://www.ncbenin.com/)

## 📄 Licence

Distribué sous licence **LGPL-3**.
