# Scan des factures fournisseurs et des dépenses (IA)

Lit une facture fournisseur, un avoir, un reçu ou un ticket (PDF ou photo) et
remplit la facture fournisseur ou la note de frais : fournisseur, lignes,
comptes, taxes, puis contrôle le résultat contre les montants imprimés.

```
PDF / photo  →  lecture par Claude  →  fournisseur, lignes, comptes, taxes  →  contrôles  →  brouillon à valider
```

Rien n'est jamais validé automatiquement : le module produit un **brouillon**
et un **rapport de contrôle**. Le comptable vérifie et confirme.

## Points d'entrée

| Où | Bouton / action | Effet |
|---|---|---|
| Comptabilité → Fournisseurs → Factures | **Scanner (IA)** en haut de la liste | dépôt d'un ou plusieurs fichiers, un brouillon par fichier |
| Formulaire d'une facture fournisseur brouillon | **Scanner (IA)** | lit la pièce jointe et remplit la facture (relecture possible) |
| Comptabilité → Fournisseurs → **Scanner des factures (IA)** | menu | même assistant que le bouton de liste |
| Notes de frais → Mes notes de frais | **Scanner (IA)** en haut de la liste, menu **Scanner des justificatifs (IA)** | une note de frais par justificatif |
| Formulaire d'une note de frais brouillon avec justificatif | **Scanner (IA)** | lit le justificatif joint |
| Documents (dossiers Finance et Boîte de réception) | actions **Scanner : facture fournisseur (IA)** et **Scanner : note de frais (IA)** | crée la facture ou la note de frais à partir du document sélectionné |
| E-mail à l'adresse d'un journal d'achat | automatique | un brouillon par facture PDF jointe, lu en tâche de fond |
| E-mail à l'adresse des notes de frais | automatique | une note de frais au nom de l'employé expéditeur, justificatif lu en tâche de fond |

Un fichier seul est lu immédiatement et le brouillon s'ouvre rempli. Plusieurs
fichiers sont lus en tâche de fond (tâche planifiée « Scan IA ») : les brouillons
apparaissent tout de suite avec le bandeau « Lecture par IA en cours ».

## Plusieurs documents dans un même PDF

Une pile de factures ou de reçus scannée d'un coup (photocopieur) peut être
déposée en un seul PDF, par n'importe quel point d'entrée. En plus du premier
document, l'IA indique les pages de chacun ; le module découpe alors le
fichier :

- le brouillon d'origine garde les pages du premier document, lu tout de suite ;
- chaque document suivant reçoit son propre brouillon (même type, journal,
  employé et mode de paiement), avec ses pages en pièce principale, lu en
  tâche de fond ;
- le fichier d'origine reste joint au premier brouillon, et le fil de chaque
  brouillon renvoie aux autres.

Une facture de plusieurs pages reste un seul document, avec ses annexes (bon de
livraison, conditions générales, verso). Un découpage incohérent (pages qui se
chevauchent, hors du fichier) n'est pas appliqué : le rapport le signale, comme
une page laissée hors de tout document. Une photo de plusieurs reçus n'est pas
découpée : un seul reçu est lu, le rapport le signale. Le découpage se
désactive par société dans le paramétrage.

## Réception par e-mail

Le module s'appuie sur les adresses e-mail standard d'Odoo, déjà en place sur
vos journaux d'achat (`vendor-bills@…`) ; l'adresse des notes de frais s'active
dans les paramètres des notes de frais (« Notes de frais par e-mail »). Les
adresses en service sont rappelées dans le paramétrage du module.

- **Factures** : Odoo crée un brouillon par facture PDF jointe (fournisseur
  deviné d'après l'expéditeur) ; le module confie le PDF au scan IA au lieu de
  l'OCR d'Odoo. Une facture électronique structurée (UBL, Factur-X) reste lue
  par Odoo. Les images jointes à un e-mail de facture sont écartées par Odoo
  (logos de signature) : envoyez les factures en PDF.
- **Notes de frais** : Odoo crée la note de frais au nom de l'employé dont
  l'adresse a envoyé l'e-mail ; le justificatif joint (PDF ou photo) est lu par
  le scan IA.
- La lecture se fait en **tâche de fond** (quelques instants après la réception),
  pour ne pas retenir la réception des e-mails pendant l'appel à l'IA.
- Chaque réception se désactive séparément, par société, dans le paramétrage.

## Ce que le module déduit

**Fournisseur.** Recherché par IFU, puis e-mail, puis nom. Introuvable, il est
créé avec ce que porte la facture (adresse, ville, pays, IFU, RCCM, téléphone,
e-mail, site, compte bancaire). Sur une fiche existante, seuls les champs
**vides** sont complétés ; une fiche retrouvée seulement par un nom voisin n'est
pas modifiée et le rapprochement est signalé à vérifier. Les coordonnées bancaires d'un fournisseur existant ne
sont **jamais** modifiées : un RIB différent de ceux connus est signalé en rouge
(fraude au changement de RIB).

**Comptes.** Pour chaque ligne, dans cet ordre :

1. une **règle** en service (Comptabilité → Configuration → Règles du scan IA),
   par fournisseur, type de dépense ou mot-clé du libellé ou du fournisseur ;
   entre plusieurs règles applicables, la plus précise l'emporte (fournisseur,
   puis mot-clé, puis type), puis la première de la liste ;
2. le compte **habituel du fournisseur**, s'il domine nettement ses factures
   déjà comptabilisées (au moins 3 fois et 75 % des lignes) ;
3. la **proposition de l'IA**, choisie dans le plan comptable de la société
   (comptes de charge et d'immobilisation, limitables par racines dans les
   paramètres) ;
4. le compte par défaut du journal.

L'origine retenue est affichée ligne par ligne dans le rapport.

**Apprentissage des corrections.** À la validation d'une facture scannée, le
module compare chaque ligne à l'imputation qu'il avait proposée. Un compte ou
des taxes corrigés par le comptable donnent une **règle proposée**, visible
« À valider » dans les règles du scan IA (lien dans le fil de la facture) :

- seul ce qui a été corrigé entre dans la règle (le compte, les taxes, ou les
  deux) ; des taxes toutes retirées, cas d'une facture non normalisée, donnent
  une règle **Sans taxes** ;
- toutes les lignes finissent sur la même imputation : règle sur le
  fournisseur seul ;
- sinon : une règle par ligne corrigée, avec le fournisseur et le libellé de la
  ligne comme mot-clé (à raccourcir avant de valider si le libellé varie d'une
  facture à l'autre, par exemple « Abonnement » plutôt que « Abonnement janvier
  2027 »).

Une règle proposée ne s'applique qu'une fois **validée** ; la même correction
répétée sur une autre facture incrémente son compteur « Corrections ». Si une
règle en service porte déjà sur les mêmes critères, la proposition reprend ce
qui n'a pas été corrigé, pour ne rien perdre en la remplaçant. Valider une règle archive celle
en service qui portait exactement sur les mêmes critères ; une règle **rejetée**
n'est plus proposée. L'apprentissage se désactive par société dans le
paramétrage. Il porte sur les factures fournisseurs, pas encore sur les notes de
frais.

**Taxes.** La TVA et l'AIB imprimées sont rapprochées des taxes d'achat d'Odoo
par taux. À taux égal, le module préfère la taxe de la bonne nature (catégorie
EDI si le module Fichier EDI est installé, sinon le libellé « AIB ») et la
variante « Immo » pour une ligne d'immobilisation. Le prix unitaire est converti
si la taxe Odoo est en prix TTC (« prix inclus »).

**Notes de frais.** Montant TTC, date, devise, fournisseur, TVA (taxe comprise),
catégorie de dépense (règle, proposition de l'IA parmi les catégories sans coût
fixe, ou catégorie générique) et, pour une catégorie générique, compte proposé.

## Vérification auprès de la DGI

Une facture normalisée (MECeF ou e-MCF) porte un **code MECeF/DGI** (6 groupes de
4 caractères, sous le QR code) et le **NIM** de la machine qui l'a émise. Le scan
les lit puis vérifie la facture sur la plateforme publique de la DGI,
[SyGMEF](https://sygmef.impots.bj/verification), comme le ferait un agent avec le
formulaire « Vérifier la facture ».

- **Confirmée** : la DGI connaît la facture et elle concorde avec le document :
  total (F CFA, à l'arrondi de la TVA par ligne près ; un AIB compris ou non
  dans le total est admis), IFU du vendeur = IFU du fournisseur, IFU de
  l'acheteur = IFU de la société. Un point que la DGI ne permet pas de
  contrôler (fournisseur sans IFU dans Odoo, facture sans IFU acheteur,
  document dans une autre devise) est indiqué « non comparé » dans le rapport.
- **Trouvée, avec écart** : la facture existe à la DGI mais l'un de ces points
  diffère (montant modifié, autre fournisseur, facture émise pour une autre
  société), ou le total n'a pas pu être lu sur la réponse de la DGI.
- **Introuvable** : la DGI ne connaît pas ce code et ce NIM. Une erreur de
  lecture est possible : corrigez le code ou le NIM dans l'onglet
  **Vérification DGI** puis cliquez sur **Vérifier à la DGI**. Sinon, la facture
  n'est pas authentique.
- **Code MECeF incomplet** : moins de 24 caractères lus.
- **NIM manquant** : le NIM n'a pas été lu et la DGI renvoie son formulaire
  sans vérifier ; saisissez-le. (Si la DGI trouve la facture sur le seul code,
  le NIM est repris de sa réponse ; si elle refuse le code ou le NIM saisis, la
  facture est « introuvable ».)
- **DGI injoignable** : la plateforme ne répond pas ; la vérification est refaite
  à la validation.

**Blocage** : tant que la DGI n'a pas confirmé la facture, elle ne peut pas être
validée (la note de frais, approuvée). À la validation, une facture trouvée est
comparée à nouveau au document, qui a pu changer depuis ; une vérification qui
n'est plus à jour (code corrigé, DGI injoignable, facture introuvable) est
refaite, jusqu'à 10 documents validés ensemble (au-delà : bouton **Vérifier à la
DGI** sur chacun). Le résultat d'une vérification refaite à la validation n'est
pas gardé si la validation est refusée : il est donné dans le message d'erreur,
et **Vérifier à la DGI** l'enregistre. Une note de frais soumise sans
confirmation de la DGI n'est pas approuvée d'office : elle attend un
approbateur, et la vérification se fait à l'approbation. Le code et le NIM
d'une note de frais ne se corrigent qu'en brouillon (l'employé ne peut plus la
modifier une fois soumise). Un responsable comptable (pour une note de frais, aussi un
responsable des notes de frais) peut **valider sans la DGI** : son nom et l'état
de la vérification sont notés dans l'historique. Corriger le code ou le NIM
annule la dérogation.

Une facture sans code MECeF (fournisseur étranger, ticket non normalisé) n'est
pas bloquée : elle garde l'alerte « Aucun code MECeF lu ». Les documents scannés
avant cette version n'ont pas de code enregistré et ne sont pas bloqués.

Filtre de recherche : « Non confirmée par la DGI » (documents à valider). Après
une panne de la plateforme, elle n'est plus interrogée pendant une minute (un
lot de documents n'attend pas la même panne à chaque document). La DGI ne
publie pas d'API de vérification : si sa page change, la plateforme est vue
comme injoignable (la validation reste bloquée, la dérogation reste possible) ;
le module est à adapter (`models/dgi_sygmef.py`).

## Les contrôles

| Contrôle | Niveau |
|---|---|
| Total HT, total des taxes, net à payer : Odoo contre facture | erreur si l'écart dépasse l'arrondi |
| TVA ou AIB imprimé sans taxe d'achat correspondante dans Odoo | alerte |
| Timbre ou autre taxe imprimée non reprise | alerte |
| IFU du fournisseur absent | alerte |
| TVA facturée sans code MECeF (société au Bénin) : TVA possiblement non déductible | alerte |
| Même fournisseur et même numéro déjà saisis | erreur |
| RIB différent de celui connu du fournisseur | erreur |
| Date dans le futur ; facture de plus d'un an | alerte ; info |
| Document peu lisible, proforma, l'IA a pris votre société pour le fournisseur | alerte / erreur |
| Fichier de plusieurs documents non découpé (découpage incohérent ou désactivé, photo), page hors de tout document | alerte |
| Facture normalisée introuvable à la DGI, en écart avec la DGI, code MECeF incomplet ; DGI injoignable | erreur (validation bloquée) ; alerte |

Résultat sur le document : bandeau vert (tout est passé), orange (points à
vérifier, détail dans l'onglet **Scan IA**) ou rouge (échec de lecture). Le
rapport est aussi posté dans le chatter. Filtres de recherche : « Scan IA à
vérifier », « Scan IA en cours », « Lu par l'IA ».

## Paramétrage

Comptabilité → Configuration → Paramètres → **Scan des factures et des dépenses (IA)** :

- **Clé API Anthropic** : vide, la clé du module « Import de relevés bancaires
  (IA) » est utilisée ;
- **Modèle** (défaut `claude-opus-5-5`) et **niveau d'effort** (défaut moyen) ;
- **Créer les fournisseurs inconnus** (activé par défaut) ;
- **Racines de comptes proposées** à l'IA (ex. `2,60,61,62,63,64,65`) ;
- **Réception par e-mail** des factures et des justificatifs (activée par défaut,
  par société), avec le rappel des adresses en service ;
- **Découper les PDF qui contiennent plusieurs documents** (activé par défaut,
  par société) ;
- **Proposer des règles à partir des corrections** (activé par défaut, par
  société) ;
- **Vérifier les factures normalisées auprès de la DGI** (activé par défaut, par
  société).

### OCR IAP d'Odoo

`account_invoice_extract` et `hr_expense_extract` sont installés avec l'envoi
automatique. Les documents créés ou lus par ce module, y compris ceux reçus par
e-mail, sont marqués pour ne pas être envoyés en plus à l'OCR payant d'Odoo. En revanche, une facture créée par
le bouton « Téléverser » standard d'Odoo part toujours à l'OCR IAP : pour
n'utiliser que ce module, passez la numérisation sur « Ne pas numériser » dans
les paramètres Comptabilité et Notes de frais.

## Données et coût

Le fichier est transmis à l'API Anthropic ; c'est le seul chemin par lequel il
sort du serveur. Le plan comptable et les catégories, identiques d'un document
à l'autre, sont mis en cache côté API pour n'être facturés pleinement qu'une
fois toutes les quelques minutes. La consommation de jetons de chaque lecture
figure en bas du rapport.

## Tableau de bord

Comptabilité → Analyse → Gestion → **Tableau de bord du scan IA** (responsables
comptables ; aussi depuis le paramétrage) : une ligne par lecture, réussie ou
non, avec le résultat des contrôles, le fournisseur, les jetons consommés et le
**coût estimé en dollars**.

- Graphique par mois et par résultat (contrôles OK, à vérifier, échec),
  tableau croisé (coût par mois), liste avec un lien vers chaque document.
- Regroupements : société, type de document, fournisseur, type de dépense,
  utilisateur, modèle IA ; filtres par période et par résultat.
- Le coût est calculé d'après le tarif public du modèle au moment de la lecture
  (`TARIFS` dans `models/moteur_ia.py`) : la facture d'Anthropic fait foi. Un
  modèle sans tarif connu compte pour 0.
- Une ligne reste si le document est supprimé (la lecture a été facturée). Un
  échec après une réponse de l'API (document trop long, réponse illisible) est
  compté avec ses jetons, même sur le bouton d'un document seul. Une panne
  avant toute réponse (API injoignable) sur ce bouton n'est pas comptée :
  l'erreur est affichée.
- Une lecture en tâche de fond (lot, e-mail, PDF découpé) est attribuée à
  l'utilisateur qui a créé le document.
- Le tableau de bord démarre avec cette version : les lectures antérieures n'y
  figurent pas.

## Pour les développeurs

- `models/moteur_ia.py` : appel à l'API, consigne et schéma JSON, sans logique
  Odoo.
- `models/scan_ia_mixin.py` : tout ce qui est commun (lecture, fournisseur,
  devise, comptes, taxes, règles, rapport, file d'attente).
- `models/dgi_sygmef.py` : interrogation de la plateforme SyGMEF et lecture de
  sa page de résultat, sans logique Odoo ; `models/scan_ia_dgi.py` : état de
  la vérification, écarts, blocage et dérogation.
- `models/account_move.py`, `models/hr_expense.py` : traduction de l'extraction
  dans les champs de chaque modèle (`_scan_ia_appliquer`).
- Tests : `tests/test_scan_ia.py`, moteur et plateforme de la DGI simulés
  (aucun appel réseau).
