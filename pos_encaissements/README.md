# Encaissements du point de vente (`pos_encaissements`)

Etat croise des encaissements **par jour, par caisse et par mode de paiement**,
destine au rapprochement avec les depots bancaires.

Odoo 19 - societe cible : SOPAI.

---

## Le probleme

Le modele `pos.payment` contient le montant, la date, la session et le mode de
paiement, mais Odoo n'en propose **aucun etat croise** : il faut lire les
paiements ligne par ligne et les reporter a la main dans un tableur.

Et `pos.payment` seul ne dit pas ce qui est entre en caisse. Il enregistre les
**reglements de commandes**, pas la **tresorerie**. Des lors que les acomptes de
commande sont utilises (`pos_acompte`), les deux divergent sur deux points :

| Evenement | Ce que le POS enregistre | Argent en caisse |
|---|---|---|
| Acompte encaisse | un `pos.acompte`, **aucun `pos.payment`** — c'est ce qui evite le recu normalise DGI | **oui** |
| Imputation de l'acompte au retrait | un `pos.payment` (mode « Acompte ») | **non** : solde le 419100 |
| Remboursement d'acompte non retire | ni l'un ni l'autre | **sortie** |

Un etat construit sur `pos.payment` compte donc exactement ce qu'il ne faut pas :
l'imputation, qui ne fait entrer aucun argent, et rate l'encaissement, qui est
bien dans le tiroir.

## Ce que le module ajoute

**Un modele de rapport `pos.encaissement.report`** (vue SQL, en lecture seule)
qui reunit les trois natures de mouvement :

| Nature | Source | Signe |
|---|---|---|
| Reglement de vente | `pos.payment`, hors modes d'imputation d'acompte | + |
| Acompte encaisse | `pos.acompte` | + |
| Remboursement d'acompte | `pos.acompte` | − |

Le total est donc l'argent reellement entre en caisse sur la periode. Compter
aussi les imputations reviendrait a compter l'acompte deux fois : une fois au
versement, une fois au retrait.

**Trois champs stockes sur `pos.payment`**, sans lesquels le regroupement est
impossible :

| Champ | Origine | Usage |
|---|---|---|
| Caisse | Session du paiement | Axe de regroupement principal |
| Journal | Journal du mode de paiement | Lien direct avec la comptabilite |
| Especes | Mode de paiement compte en especes | Separer especes et paiements electroniques |

Et quatre vues : **croisee**, liste detaillee, graphique, recherche.

### Le journal d'un acompte

Il suit la meme regle que l'ecriture d'acompte (`pos.acompte._acompte_journal`) :
le journal de la **caisse** pour un acompte en especes, celui du **mode de
paiement** sinon. L'etat et la comptabilite montrent donc le meme journal.

## L'assistant : periode, puis Excel ou PDF

**Point de vente > Analyse > Etat des encaissements.**

On y saisit une periode, eventuellement une selection de caisses, et on choisit
si les colonnes sont les **modes de paiement** ou les **journaux comptables**.
Trois sorties :

| Bouton | Resultat |
|---|---|
| Excel | Fichier `.xlsx` mis en forme, telecharge immediatement |
| PDF | Etat imprimable, A4 paysage |
| Afficher a l'ecran | La vue croisee, filtree sur la meme periode |

Les deux fichiers presentent le meme tableau : une ligne par jour, regroupee par
caisse, une colonne par mode de paiement ou par journal, un sous-total par caisse
et un total general. Les trois sorties partagent le meme calcul et la meme
source, elles ne peuvent donc pas diverger.

### Les colonnes d'acompte

Un acompte ne porte pas de mode de paiement « Acompte » : il porte celui
qu'a utilise le caissier — Especes, Mobile Money, cheque. L'argent est donc
entre par ce mode-la, et il part au depot avec le reste.

Mais il ne provient pas d'une vente du jour. Chaque mode ayant recu des acomptes
donne donc **deux colonnes** :

| Colonne | Contenu |
|---|---|
| `Especes` | reglements de vente |
| `Especes (acompte)` | acomptes encaisses, **remboursements deduits** |

Les deux colonnes se suivent, et celle d'acompte est signalee par une teinte plus
claire. Le sous-total par caisse additionne les deux : il reste egal au montant
reellement encaisse, donc comparable au billetage.

Un mode de paiement qui n'a recu aucun acompte sur la periode ne produit qu'une
colonne : le tableau ne s'elargit que la ou l'information existe.

## La vue croisee

**Point de vente > Analyse > Encaissements.**

L'ecran s'ouvre sur la vue croisee, filtree sur le mois en cours :

* en lignes : la caisse, puis le jour
* en colonnes : le mode de paiement
* en valeur : le montant encaisse

Chaque cellule donne donc le total encaisse un jour donne, sur une caisse donnee,
par un mode de paiement donne. Les totaux de ligne et de colonne se calculent
automatiquement.

Le **bouton de telechargement** de la vue croisee produit un fichier tableur
reprenant exactement le tableau affiche, pret a etre rapproche des depots.

Le filtre **Nature** isole au besoin les reglements de vente, les acomptes
encaisses ou les remboursements.

## Pour le rapprochement bancaire

Le regroupement par **Journal** est le plus direct : chaque mode de paiement
alimente un journal comptable, et c'est ce journal qui se rapproche du releve
bancaire ou du brouillard de caisse.

Chez SOPAI, chaque caisse dispose de ses propres journaux — il existe par exemple
deux journaux `CAISSE RECETTE` distincts. Regrouper par journal separe donc
naturellement les caisses.

## Filtres disponibles

* Periode : aujourd'hui, 7 derniers jours, ce mois, mois dernier
* Nature : especes / autres que especes ; vente / acompte / remboursement
* Regroupements : jour, caisse, mode de paiement, journal, nature, session, caissier

Pour une periode libre, utiliser le filtre personnalise sur la date.

## Installation et mise a jour

Le module depend de **`pos_acompte`** : sans lui, les acomptes encaisses
resteraient invisibles et l'etat serait faux.

Applications > Mettre a jour la liste des applications > rechercher
**encaissements** > Installer.

> **Ordre de mise a jour.** Mettre a jour **`pos_acompte` d'abord**, puis
> `pos_encaissements` (ou les deux ensemble). `pos_acompte` ajoute le champ
> `refund_date`, que la vue SQL utilise pour dater les remboursements. Si la
> colonne manque encore, la vue se replie sur la date de modification de
> l'acompte et un avertissement est journalise : rien ne casse, mais la date
> exacte n'est retablie qu'apres mise a jour de `pos_acompte`.

L'acces est reserve au groupe *Point de vente / Responsable*, en lecture seule.

> **Duree d'installation.** Les trois champs ajoutes a `pos.payment` sont
> stockes : Odoo les calcule sur tout l'historique des paiements au moment de
> l'installation. Avec environ 135 000 paiements chez SOPAI, comptez jusqu'a une
> minute. C'est une operation unique.

## Limites

* Les mouvements sont pris tels qu'enregistres en caisse, sessions ouvertes
  comprises. Une session non cloturee apparait donc dans l'etat.
* Les remboursements de vente figurent en negatif, comme dans Odoo.
* Un acompte encaisse autrement qu'en especes (mobile money, cheque) n'a aucune
  ligne de caisse : il apparait dans l'etat au titre de son mode de paiement,
  mais il n'entre pas dans le fonds de caisse attendu a la cloture.
* Le decoupage par jour suit le fuseau horaire de l'utilisateur connecte.

## Structure

```
pos_encaissements/
├── models/pos_encaissement_report.py   la vue SQL : ventes + acomptes − remboursements
├── models/pos_payment.py               les trois champs stockes
├── wizard/                             assistant periode → Excel / PDF / ecran
└── views/                              vue croisee, liste, graphique, recherche, menu
```
