# Module FEC pour Odoo 19 Enterprise

Module d'**export** et d'**import** du Fichier des Écritures Comptables (FEC)
au format SYSCOHADA / OHADA pour Odoo 19 Enterprise.

## Fonctionnalités

### Export FEC
- 18 colonnes officielles (`JournalCode`, `JournalLib`, `EcritureNum`,
  `EcritureDate`, `CompteNum`, `CompteLib`, `CompAuxNum`, `CompAuxLib`,
  `PieceRef`, `PieceDate`, `EcritureLib`, `Debit`, `Credit`,
  `EcritureLet`, `DateLet`, `ValidDate`, `Montantdevise`, `Idevise`)
- Filtrage par période, société, journaux
- Encodage UTF-8 BOM (compatible Excel et outils de contrôle FEC)
- Séparateur configurable (`;`, `|`, tabulation)
- Inclusion optionnelle des écritures non validées

### Import FEC
- Détection automatique du séparateur et de l'encodage
- Compatibilité avec les variantes de noms de colonnes (Sage / SOPAI :
  `CodeJournal`, `NumEcriture`, `MontDebit`, etc.)
- Aperçu détaillé avant import :
  - Total débit / crédit, écart global
  - Nombre de pièces déséquilibrées (bloquant à l'import)
  - Liste des comptes, journaux et partenaires à créer
- Création automatique des comptes manquants avec mapping intelligent par
  classe SYSCOHADA :

  | Classe / sous-classe | Type Odoo |
  |---|---|
  | 10-11 (Capital, réserves) | `equity` |
  | 12-13 (Report à nouveau, résultat) | `equity_unaffected` |
  | 16-19 (Emprunts) | `liability_non_current` |
  | 20-24, 28-29 (Immobilisations) | `asset_fixed` |
  | 31-39 (Stocks) | `asset_current` |
  | 40 (Fournisseurs) | `liability_payable` |
  | 41 (Clients) | `asset_receivable` |
  | 42-44 (Personnel, État) | `liability_current` |
  | 52-53, 57 (Banque, caisse) | `asset_cash` |
  | 60-69 (Charges) | `expense` / `expense_depreciation` |
  | 70-79 (Produits) | `income` |
  | 88 (Résultat) | `equity_unaffected` |
  | 90-99 (Engagements) | `off_balance` |

- Création automatique des journaux manquants avec détection du type
  (`sale`, `purchase`, `cash`, `bank`, `general`)
- Création automatique des partenaires depuis les comptes auxiliaires
  (`CompAuxNum` → `res.partner.ref`)
- Conservation de la traçabilité : `fec_ecriture_num`, `fec_piece_ref`,
  `fec_import_id` sur chaque `account.move`
- Choix entre import en brouillon ou validation immédiate

### Historique et annulation
- Modèle `fec.import.log` qui conserve : fichier original, statistiques,
  utilisateur, date
- Bouton **Annuler l'import** : repasse en brouillon et supprime toutes les
  pièces créées par cet import

## Sécurité

- **Utilisateur FEC** (`group_fec_user`) : peut exporter et consulter
  l'historique
- **Gestionnaire FEC** (`group_fec_manager`) : peut importer un fichier
  et annuler des imports

## Installation

```bash
# Copier le module dans le répertoire des addons
cp -r fec /chemin/vers/odoo/addons/

# Mettre à jour la liste des modules dans Odoo
# Apps → Update Apps List

# Installer "FEC - Fichier des Écritures Comptables (SYSCOHADA)"
```

## Utilisation

**Export** : Comptabilité → Reporting → FEC → Exporter FEC

**Import** : Comptabilité → Reporting → FEC → Importer FEC
1. Charger le fichier
2. Cliquer sur **Analyser le fichier**
3. Vérifier l'aperçu (équilibre, comptes/journaux/partenaires à créer)
4. Cliquer sur **Importer**

## Limitations connues

- Le **lettrage** (`EcritureLet` / `DateLet`) est conservé dans des champs
  custom mais n'est pas converti en lettrage Odoo natif
  (`full_reconcile_id`) au premier import. Un lettrage automatique
  ultérieur est possible mais non implémenté ici.
- Le **multi-devises** est supporté à l'export mais pas à l'import (les
  colonnes `Montantdevise` / `Idevise` sont ignorées au profit du montant
  en devise de la société).
- Pas de **rapport d'erreurs détaillé** dans le log : les lignes
  rejetées (compte introuvable et création désactivée) sont silencieusement
  ignorées. À améliorer si besoin.

## Licence

LGPL-3
