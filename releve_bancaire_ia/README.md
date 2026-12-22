# Import de relevés bancaires (IA)

Alternative gratuite et vérifiable à l'OCR IAP d'Odoo
(`account_bank_statement_extract`, déjà installé sur l'instance).

## Comment ça marche

```
PDF / JPG / PNG  →  extraction  →  contrôles bloquants  →  relevé bancaire (brouillon)
```

L'extraction se fait en **deux étages** :

| Étage | Quand | Coût | Données |
|---|---|---|---|
| **1. Lecture locale** | PDF texte à colonnes | gratuit | ne sortent jamais du serveur |
| **2. Moteur Claude** | scan, photo, PDF image, banque inconnue | facturé à l'usage | envoyées à l'API Anthropic |

L'étage 1 n'est retenu **que si la chaîne des soldes boucle**. Un gabarit qui
dérape bascule automatiquement sur l'étage 2 plutôt que de produire des montants
faux — c'est ce qui rend l'hybride sûr.

## Les contrôles

Le relevé n'est pas généré tant que les chiffres ne bouclent pas :

1. **Chaîne des soldes** — `solde(N) = solde(N-1) + montant signé`, sur toutes
   les lignes. Les lignes fautives s'affichent en rouge avec leur écart.
2. **Recoupement des totaux** — total débits, total crédits et solde de clôture
   imprimés sur le relevé comparés aux montants calculés.

Si le relevé n'a pas de colonne de solde, le contrôle 1 est signalé comme non
applicable et seul le contrôle 2 s'applique.

## Convention

Colonne **Montant** unique : **débit négatif, crédit positif**. C'est aussi la
convention du champ `amount` de `account.bank.statement.line`, donc le passage
en compta est direct.

## La colonne chèque

Le numéro de chèque est extrait comme le reste : depuis la colonne dédiée du
relevé quand elle existe, sinon depuis le libellé (`CHQ 1234567`,
`CHEQUE N 1234567`). Il reste corrigeable ligne à ligne avant génération.

Seul, ce module se contente de le stocker sur l'opération lue. Installé avec
**Chèques bancaires**, le numéro passe sur la ligne de relevé et sert de clé
de rapprochement. Les modules qui ajoutent une colonne au relevé se greffent
sur `_valeurs_ligne_releve()` plutôt que de réécrire `action_generer()`.

## Utilisation

Comptabilité → Comptabilité → **Importer un relevé (IA)**

1. Déposer le fichier, choisir le journal de banque.
2. **Lire le fichier** — les opérations apparaissent.
3. Vérifier / corriger (les lignes en anomalie sont en rouge).
4. **Générer le relevé bancaire** — crée un `account.bank.statement` en
   brouillon, le fichier source y reste attaché en pièce jointe.

## Configuration

Comptabilité → Configuration → Paramètres → **Import de relevés bancaires (IA)**

* **Clé API Anthropic** — nécessaire uniquement pour l'étage 2.
* **Modèle** — `claude-opus-5` par défaut.
* **Niveau d'effort** — `medium` suffit pour un relevé lisible.

## Dépendances Python

Déclarées dans le `requirements.txt` à la racine du dépôt (installées par
Odoo.sh au build) :

* `pdfplumber` — étage 1
* `anthropic` — étage 2

Sans `anthropic`, l'étage 1 fonctionne normalement ; l'étage 2 affiche un
message explicite au lieu de planter.

## Confidentialité

À l'étage 2, le relevé complet est transmis à l'API Anthropic. Pour un dossier
client, ce point doit être assumé explicitement. Laisser la clé API vide
désactive de fait l'étage 2 : seuls les PDF texte sont alors importables.
