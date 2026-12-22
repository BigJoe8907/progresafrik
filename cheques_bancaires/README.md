# Chèques bancaires

Le chèque devient un objet du système, pas une case texte remplie au moment
de payer.

```
Carnet reçu de la banque  →  chèques générés  →  choisi au paiement  →  rapproché par son numéro
```

## Ce que le standard ne fait pas

| Standard Odoo 19 | Ici |
|---|---|
| `check_number` est une case texte libre, saisie au paiement | le numéro est **choisi** parmi les chèques disponibles du carnet |
| aucun suivi des carnets, aucun état par chèque | carnets, plages, états, chèques rejetés, chèques annulés |
| chèque **sortant** uniquement (impression) | chèques **reçus** aussi, avec méthode de paiement dédiée |
| pas de colonne chèque sur le relevé | colonne reprise à l'import, clé de rapprochement |
| un modèle de rapprochement ne sait plus retrouver une pièce en 19.0 | rapprochement par numéro de chèque, bouton + tâche planifiée |

## Cycle de vie

```
Disponible ──► Affecté ──► Émis ──► Encaissé
                  │          │
                  └──────────┴──► Annulé / Rejeté
```

* **Disponible** — chèque vierge en carnet.
* **Affecté** — rattaché à un paiement encore en brouillon.
* **Émis** — le paiement est comptabilisé. Pour un chèque reçu : en portefeuille.
* **Encaissé** — la ligne de relevé portant ce numéro a été rapprochée.
* **Rejeté** — impayé revenu de la banque.

## Utilisation

### 1. Enregistrer un carnet

Comptabilité → Comptabilité → Chèques → **Carnets de chèques**

Référence, journal de banque, premier numéro, nombre de chèques, puis
**Générer les chèques**. Les zéros de tête sont conservés : `0000123` produit
`0000123`, `0000124`, etc. Le bouton est rejouable sans créer de doublon.

Deux carnets d'un même journal ne peuvent pas se recouvrir — le standard
impose déjà l'unicité du numéro de chèque par journal, autant refuser le
recouvrement là où il se voit.

La génération passe le carnet de **Brouillon** à **Généré** : journal,
premier numéro et nombre de chèques sont alors figés.

**Allonger un carnet** : **Remettre en brouillon**, augmenter le nombre de
chèques, puis **Générer les chèques**. Seuls les numéros manquants sont
créés ; les chèques déjà générés, utilisés ou non, ne bougent pas.

* Réduire ou décaler la plage retire les chèques encore *Disponibles* qui en
  sortent. Un chèque déjà utilisé (affecté, émis, encaissé, rejeté, annulé)
  ne sort jamais du carnet : la plage qui l'exclurait est refusée.
* Si la référence se termine par la plage (`ATLANTIQUE 5555026-5555075`),
  elle suit : `ATLANTIQUE 5555026-5555100`. Une référence libre n'est pas
  touchée.
* En brouillon, les chèques existants restent utilisables ; un chèque sorti
  de la nouvelle plage n'est plus proposé au déboursement.

### 2. Payer par chèque

Sur une facture → **Enregistrer un paiement** → méthode « Checks » →
le champ **Chèque** propose les numéros disponibles du carnet rattaché au
journal choisi.

À la comptabilisation : le chèque passe en *Émis*, et son numéro est reporté
sur le champ standard `check_number`, donc l'impression de chèque et les
libellés d'écriture continuent de fonctionner.

Un chèque ne couvre qu'un seul paiement : si l'assistant s'apprête à en
générer plusieurs, il le dit au lieu de laisser passer une erreur de
contrainte.

### 3. Encaisser un chèque client

Comptabilité → Comptabilité → Chèques → **Chèques reçus** : numéro, banque
tirée, tireur, montant. Puis au paiement, méthode **Chèque reçu** (ajoutée
sur les journaux de banque par ce module) et sélection du numéro.

### 4. Rapprocher

Le champ **N° de chèque** est alimenté automatiquement à l'import d'un relevé
(voir plus bas), et saisissable à la main à quatre endroits :

| Où | Quoi |
|---|---|
| Rapprochement bancaire, liste des transactions | colonne, en lecture et correction |
| Rapprochement bancaire, **Nouvelle transaction** | champ de saisie, sous le partenaire |
| Relevé bancaire, onglet des lignes | colonne, pour un relevé saisi à la main |
| Écran **Chèques à rapprocher** | colonne éditable |

Dès que le numéro est saisi, le chèque du registre et son tiers se
remplissent : si rien ne vient, c'est que le numéro n'existe pas pour ce
compte bancaire, et vous le voyez tout de suite.

Trois chemins :

* le **bouton « Rapprocher »** sur la ligne, écran *Chèques à rapprocher* ;
* le **bouton de lot** sur une sélection de lignes ;
* la **tâche planifiée** quotidienne, qui traite les lignes non rapprochées
  portant un numéro.

Le rapprochement peut aussi se faire dans l'écran standard de rapprochement
bancaire : dès que la ligne d'attente du paiement est lettrée avec la ligne
de relevé, le chèque passe *Encaissé* ; si le rapprochement est annulé, il
redevient *Émis*.

Dans les trois chemins du module, la règle est la même : **le lettrage
automatique n'a lieu que si le montant correspond exactement**. Sinon le chèque est rattaché à la
ligne, la ligne reste ouverte, et l'arbitrage revient au comptable. Un écart
n'est jamais absorbé en silence.

Si la colonne chèque est absente du relevé, le numéro est cherché dans le
libellé (`CHQ 1234567`, `CHEQUE N 1234567`, `CH. 1234567`), et les zéros de
tête sont neutralisés dans la comparaison : `0000123` du carnet rapproche
`123` du relevé.

### 5. Annuler, rejeter, remplacer

Sur le chèque : **Annuler / remplacer** (mal libellé, perdu, détérioré) ou
**Rejet bancaire** (refusé ou retourné impayé). L'assistant demande le motif
et le procès-verbal, puis propose le chèque suivant du carnet comme
remplaçant.

| Situation | Effet |
|---|---|
| Chèque vierge | annulé, numéro conservé dans la séquence |
| Paiement en brouillon | annulé ; le remplaçant prend sa place sur le paiement |
| Paiement comptabilisé, chèque non débité | annulé ou rejeté ; le remplaçant reprend **le même paiement** (même écriture, numéro changé dans le mémo et les libellés) |
| Paiement comptabilisé, sans remplaçant | le paiement est annulé : plus de chèque, plus d'écriture |
| Chèque débité puis recrédité | rejeté ; le recrédit se passe au relevé, le remplacement est un nouveau paiement |

L'ancien chèque garde son paiement d'origine et pointe vers son remplaçant.

## Portage : chèques tirés pour le compte d'un tiers

Un carnet peut être tiré **pour le compte de** un mandant (ex. SOPAI), avec
un **compte de mandat** (ex. 473110). Ses chèques :

* imposent ce compte comme contrepartie du paiement, quel que soit le
  bénéficiaire ;
* ne sont pas proposés dans « Enregistrer un paiement » depuis une facture de
  la société, et y sont refusés s'ils sont forcés ;
* sont regroupés dans **Chèques → Chèques du portage**.

Réciproquement, un paiement par chèque passé sur un compte de mandat doit
consommer un chèque de portage.

Le standard 19.0 masque la contrepartie du paiement et la limite aux comptes
clients / fournisseurs. Sur un journal où **Contrepartie libre sur les
paiements** est cochée (onglet *Paiements sortants*), le champ « Compte de
contrepartie » apparaît sur le paiement et accepte tout compte non bancaire.

Le type **barré / au porteur** est porté par le carnet. Un chèque au porteur
remis sans **décharge** jointe ressort en rouge et dans le filtre « Porteur
sans décharge ». Le **montant en lettres** est affiché sur le chèque.

## Lien avec l'import de relevés

Ce module s'appuie sur **Import de relevés bancaires (IA)** :

1. le moteur de lecture (local ou Claude) extrait la colonne « chèque » du
   relevé, au même titre que le libellé et le montant ;
2. l'écran de pré-validation affiche la colonne, corrigeable ligne à ligne ;
3. à la génération du relevé, le numéro atterrit sur la ligne de relevé.

Le numéro est aussi ajouté au libellé (`... - CHQ 1234567`) quand il n'y est
pas déjà : le moteur de suggestions standard ne lit que le libellé, et sans
cela la ligne n'est proposée contre aucun paiement tant que le rapprochement
dédié n'est pas passé.

## À savoir avant d'installer

* **Numérotation manuelle des chèques** : sans effet sur un paiement qui
  porte un chèque du registre. Le standard tire alors son numéro de la
  séquence du journal et écrasait celui choisi en brouillon ; ici la
  séquence est ignorée pour ce paiement, et le numéro du carnet reste.
* **Numéros numériques** : le standard refuse un `check_number` non
  numérique. Les chèques émis sont donc contrôlés à la saisie.
* **Odoo Enterprise** : la colonne dans l'écran de rapprochement se greffe
  sur la vue de `account_accountant`. L'écran *Chèques à rapprocher* fourni
  par le module, lui, ne dépend de rien.
* **Multi-devises** : le lettrage automatique est neutralisé quand la devise
  de l'écriture diffère de celle du relevé. La ligne part en revue manuelle.

## Modèles

| Modèle | Rôle |
|---|---|
| `cheque.carnet` | carnet physique : plage de numéros sur un journal |
| `cheque.bancaire` | un chèque, son état, son paiement, sa ligne de relevé |
| `account.payment.cheque_id` | le chèque consommé par le paiement |
| `cheque.annulation.wizard` | annulation / rejet, motif, PV, remplacement |
| `account.journal.contrepartie_libre` | ouvre la contrepartie des paiements à tout compte non bancaire |
| `account.bank.statement.line.numero_cheque` | la colonne chèque du relevé |
