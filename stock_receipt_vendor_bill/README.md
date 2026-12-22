# Facture fournisseur depuis une réception — `stock_receipt_vendor_bill`

Odoo **19.0**. Permet de générer la facture fournisseur, et donc les écritures
comptables, directement depuis une réception saisie dans Inventaire (sans bon de
commande).

## Le flux

1. Inventaire → Réceptions → on saisit et on valide la réception à la main.
2. Sur la réception validée, bouton **Charger la facture** : l'explorateur de
   fichiers s'ouvre, on choisit le PDF reçu du fournisseur.
3. C'est tout. La facture brouillon est créée dans la comptabilité et affichée,
   le document joint. Aucun dialogue intermédiaire.

Le brouillon est monté à partir de la réception :
   - une ligne par mouvement reçu, avec la quantité réellement reçue ;
   - le prix unitaire connu (tarif fournisseur en vigueur, remise comprise,
     sinon le coût de l'article), converti dans la devise de la facture ;
   - les taxes d'achat de l'article, passées par la position fiscale ;
   - le compte comptable déduit de la catégorie d'article ;
   - la distribution analytique (colonne masquée par défaut).
Les prix proposés viennent du tarif fournisseur ou du coût article : c'est une
base de travail, pas une vérité. La comptabilité corrige les montants et saisit
la référence de la facture **sur le brouillon**, en regard du PDF joint, puis
valide. Une copie du document reste sur la réception.

Réception et facture restent liées dans les deux sens (boutons statistiques).

Le module ne comptabilise jamais la facture lui-même : la validation reste une
décision du comptable, ce qui préserve la séparation des tâches entre le
magasin, qui constate la réception, et la comptabilité, qui engage l'écriture.

## Plusieurs réceptions sur une facture

Dans la **vue liste des transferts** : cocher les réceptions concernées, puis
*Actions → Charger la facture*. Même geste que sur une réception seule —
l'explorateur de fichiers s'ouvre, et une facture brouillon unique regroupe les
lignes de toutes les réceptions cochées. Aucun dialogue.

Le document chargé est rattaché à **chacune** des réceptions du lot, en plus
d'être joint à la facture : chaque réception montre ainsi le document avec
lequel elle a été facturée.

Une sélection qui ne peut pas tenir sur une seule facture est refusée avec un
message explicite : fournisseurs différents, sociétés différentes, réception non
validée, liée à un bon de commande, ou déjà facturée.

## Choix de conception

**Comptes utilisés.** En valorisation `periodic` (inventaire périodique — le
paramétrage actuel de toutes les catégories), la réception ne génère aucune
écriture : la facture porte donc la charge, sur le compte de charge de la
catégorie d'article. En valorisation `real_time`, la réception a déjà débité le
compte de stock par le crédit du compte d'interim ; la facture solde alors le
compte d'interim (`stock_input`). Le module applique automatiquement l'un ou
l'autre, article par article.

**Réceptions issues d'un bon de commande.** Elles sont volontairement exclues :
elles gardent le flux de facturation achat standard d'Odoo. Leur statut de
facturation est affiché comme *Non facturable*.

**Une seule facture par réception.** Une réception déjà rattachée à une facture
non annulée ne peut pas être refacturée. Le contrôle est refait au moment de la
création, pour couvrir le cas de deux utilisateurs simultanés.

## Installation

Copier le dossier dans un répertoire d'addons, puis :

```bash
odoo -u stock_receipt_vendor_bill -d <base>   # mise à jour
odoo -i stock_receipt_vendor_bill -d <base>   # première installation
```

Dépendances : `stock`, `account`, `stock_account` (toutes déjà installées).

> À l'installation, le champ stocké `billing_state` est calculé pour tous les
> transferts existants. Sur une base avec beaucoup d'historique, prévoir une
> fenêtre de maintenance pour la première installation.

## Droits

L'assistant est accessible aux groupes *Utilisateur Inventaire*
(`stock.group_stock_user`) et *Facturation* (`account.group_account_invoice`).
Le bouton *Créer la facture fournisseur* n'est visible que pour le groupe
Facturation.
