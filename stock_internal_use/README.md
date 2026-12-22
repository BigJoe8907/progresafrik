# Consommation Interne (`stock_internal_use`)

Permet au magasinier de sortir du stock les produits qu'il consomme en interne,
et de suivre cette consommation en quantité et en valeur.

Pas de nouvel objet métier, pas de circuit de validation : le magasinier
travaille dans l'écran **Transfert** habituel d'Inventaire.

## Ce que le module installe

| Élément | Rôle |
| --- | --- |
| Emplacement virtuel **Consommation Interne** | Emplacement de type *Perte d'inventaire*, créé par société, qui reçoit ce qui est consommé. |
| Type d'opération **Consommation Interne** | Créé pour chaque entrepôt : stock de l'entrepôt → emplacement virtuel, séquence `<CODE>/USI/00001`. |
| Compte de charge | Posé sur l'emplacement virtuel via `valuation_account_id`. Odoo re-qualifie alors en charge les produits qui y sont envoyés. |
| Champs sur le transfert | Magasinier, entrepôt utilisé et raison de consommation, dans le bloc principal du formulaire. |
| Champ **date d'utilisation** | Date modifiable, pré-remplie à aujourd'hui, sur laquelle le rapport se base. |
| Champs **preneur** et **raison de consommation** | Textes libres, obligatoires, saisis sur chaque sortie. |
| Bouton **Retour au stock** | Génère le transfert inverse, à valider, qui contrepasse l'écriture. |
| Menu **Opérations → Consommation Interne** | Liste des sorties de consommation interne, avec le type d'opération pré-rempli à la création. |
| Rapport **Consommation Interne** | Liste, tableau croisé et graphique des quantités et des valeurs consommées. |

## Prérequis sur la base

Deux réglages doivent être en place, sinon le module fonctionne à moitié :

1. **Inventaire → Configuration → Paramètres → Emplacements de stockage** doit
   être activé. Sans lui, Odoo désactive les types d'opération internes et
   l'emplacement virtuel n'est pas sélectionnable.
2. Les **catégories de produits concernées doivent être en valorisation
   d'inventaire automatique**. En valorisation manuelle, la sortie de stock a
   bien lieu et le rapport reste alimenté, mais Odoo ne génère aucune écriture
   comptable — la charge devra être passée autrement.

## Configuration

*Inventaire → Configuration → Paramètres → Consommation Interne → **Compte de charge
consommation interne***.

Le compte choisi est recopié sur l'emplacement virtuel de la société. Le
changer plus tard n'affecte que les sorties postérieures.

Le même écran porte l'**entrepôt par défaut**, utile dès qu'il y a plusieurs
entrepôts : il pré-remplit les nouvelles sorties créées depuis le menu, sans
jamais empêcher d'en choisir un autre sur un bon donné. S'il est laissé vide et
qu'un seul entrepôt dispose d'un type d'opération *Consommation Interne*, c'est
celui-là qui est pris.

## Utilisation

1. *Inventaire → Opérations → **Consommation Interne** → Nouveau* (la carte **Consommation
   Interne** de la vue d'ensemble mène au même endroit). S'il n'existe qu'un
   seul entrepôt, le type d'opération est déjà rempli.
2. Ajouter les lignes de produits, puis **Valider**.
   Le stock baisse et, si la valorisation est automatique, l'écriture
   crédit stock / débit charge est générée.
3. Le formulaire porte, sous *Type d'opération*, le **magasinier**
   (pré-rempli avec l'utilisateur connecté), la **date d'utilisation**, le
   **preneur**, l'**entrepôt utilisé** et la **raison de consommation** ; seul
   l'entrepôt n'est pas obligatoire, puisqu'il est déduit.

   La date d'utilisation est pré-remplie à aujourd'hui mais reste modifiable :
   elle sert aux sorties saisies après coup, celles du vendredi enregistrées le
   lundi. Elle est distincte de la *date effective* d'Odoo, qui reste la date
   de validation.
   L'entrepôt est affiché grisé : il découle du *type d'opération*, chaque
   entrepôt ayant le sien. Pour sortir d'un autre entrepôt, on change le type
   d'opération, et l'entrepôt suit.

   Le formulaire n'affiche aucun montant : la valeur consommée se lit dans le
   rapport *Consommation Interne*, qui la reprend de la valorisation réelle des
   mouvements.

   Ces champs ne sont visibles que sur les transferts de consommation interne.
   *Responsable*, le champ standard d'Odoo, y est au contraire masqué : il
   ferait doublon avec *Magasinier*. Il reste en place sur les réceptions et
   les livraisons, où Odoo s'en sert.

   Le module remonte enfin *Responsable* et *Politique d'expédition* depuis
   l'onglet *Info complémentaire* vers le bloc principal — cette remontée-là
   vaut pour **tous** les types de transfert.
4. Une erreur de saisie se corrige avec **Retour au stock**, qui crée le
   transfert inverse. Il reste à valider, pour pouvoir n'en rendre qu'une
   partie.

## Rapport

*Inventaire → Rapports → **Consommation Interne***.

Une ligne par mouvement validé touchant l'emplacement de consommation interne.
La colonne **Date d'utilisation** — et donc les regroupements par mois — reprend
la date saisie sur le transfert, pas sa date de validation. Les mouvements
antérieurs à la version 19.0.3.2.0 retombent sur leur date de validation.
Regroupements fournis : article, catégorie d'article, magasinier, preneur,
raison de consommation, entrepôt, emplacement de stock, mois.

Deux conventions à connaître :

- Un **retour au stock compte négativement**, si bien que tout total affiché est
  une consommation **nette**.
- La **quantité est exprimée dans l'unité du mouvement**. Un produit saisi
  tantôt en boîtes tantôt en unités additionne des unités différentes ; la
  colonne **Valeur**, elle, est toujours sommable.

Le **magasinier** du rapport est celui indiqué sur le transfert ; pour les
mouvements antérieurs à la version 19.0.1.1.0, qui n'ont pas ce champ, le
rapport retombe sur l'utilisateur qui a saisi le mouvement (`create_uid`).

## Preneur et raison de consommation

Deux champs **texte libre**, obligatoires sur les sorties de consommation
interne. Le **preneur** est la personne à qui le magasinier remet les produits :
texte libre justement pour pouvoir nommer un ouvrier, un chauffeur ou un
prestataire qui n'a pas de compte Odoo.

Le rapport permet de regrouper par preneur, ce qui répond à « qui a pris quoi,
et pour combien, ce mois-ci ».

## Raison de consommation

Champ **texte libre** sur le transfert, obligatoire sur les sorties de
consommation interne. Le magasinier y écrit ce qu'il veut : « entretien
atelier », « fournitures accueil », « remplacement filtre chariot »…

Le rapport regroupe sur ce texte tel quel. Deux formulations qui ne diffèrent
que par une majuscule ou un pluriel comptent donc pour deux lignes distinctes —
c'est la contrepartie de la saisie libre. Si le regroupement devient trop
émietté, la piste est de revenir à une liste fermée, ce que le module a
comporté jusqu'à la version 19.0.2.3.0.

## Notes techniques

Le module s'appuie sur la valorisation refondue d'Odoo 19 : `stock.move` porte
directement `value`, `is_in`, `is_out` et `account_move_id`, et `stock.location`
un unique `valuation_account_id`. Les mécanismes antérieurs
(`stock.valuation.layer`, `valuation_in_account_id` /
`valuation_out_account_id`) n'existent plus et ne sont pas utilisés.

Le type d'opération et l'emplacement virtuel étant créés en Python, aucun
fichier `.po` ne peut les atteindre : leurs noms sont traduits par
[`naming.py`](naming.py), et le script de migration `19.0.1.1.0` renomme ceux
qui existaient déjà.

Le type d'opération est créé en Python, pas en XML : chaque entrepôt a le sien,
et les entrepôts créés après l'installation sont servis par la surcharge de
`stock.warehouse.create`. Le `post_init_hook` s'occupe des entrepôts déjà en
place au moment de l'installation.
