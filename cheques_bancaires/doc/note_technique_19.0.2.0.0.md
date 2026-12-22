# Note technique — `cheques_bancaires` 19.0.2.0.0

Évolutions demandées pour le portage de trésorerie OLA HOLDING / SOPAI
(note de paramétrage du 23/10/2026, section 5). Version précédente :
19.0.1.0.4, installée en base de test le 20/10/2026.

Aucune écriture comptable n'est créée par le module. Les écritures restent
celles du paiement standard ; le module fixe sa contrepartie, son numéro de
chèque, et suit l'état du chèque.

## 1. Objets et champs ajoutés

| Objet | Champ | Type | Rôle |
|---|---|---|---|
| Carnet (`cheque.carnet`) | `type_cheque` | barré / au porteur | Type des chèques du carnet (défaut : barré) |
| | `pour_compte_de_id` | partenaire | Mandant pour le compte duquel les chèques sont tirés (SOPAI) |
| | `compte_mandat_id` | compte | Contrepartie imposée aux paiements (473110) |
| Chèque (`cheque.bancaire`) | `type_cheque`, `pour_compte_de_id` | repris du carnet, stockés | Liste, filtres, regroupements |
| | `montant_lettres` | calculé | Montant en lettres à recopier sur le chèque |
| | `decharge_requise`, `decharge_manquante` | calculés, stockés | Chèque au porteur ; remis sans décharge jointe |
| | `decharge_fichier`, `decharge_date`, `decharge_signataire` | saisis | Décharge du bénéficiaire |
| | `motif`, `pv_fichier` | saisis par l'assistant | Motif d'annulation ou de rejet, procès-verbal |
| | `payment_origine_id`, `remplace_par_id`, `remplace_id` | liens | Paiement réglé avant annulation ; chèque de remplacement |
| Journal (`account.journal`) | `contrepartie_libre` | case à cocher | Affiche et ouvre la contrepartie des paiements du journal |
| Paiement (`account.payment`) | `pour_compte_de_id`, `contrepartie_libre` | affichage | Repris du chèque et du journal |
| Assistant (`cheque.annulation.wizard`) | — | nouveau, transitoire | Annuler / rejeter / remplacer un chèque |

## 2. Comportements du standard modifiés

| Élément standard | Avant | Après |
|---|---|---|
| `account.payment.destination_account_id` (contrepartie) | Masqué en 19.0 ; limité aux comptes clients / fournisseurs ; recalculé depuis le partenaire | Visible et modifiable en brouillon sur les journaux « contrepartie libre », ouvert à tout compte non bancaire. Forcé au compte de mandat quand le chèque vient d'un carnet de portage. Sur un paiement comptabilisé, toujours égal à la contrepartie de son écriture. |
| `account.payment.check_manual_sequencing` | Repris tel quel du journal | Faux pour un paiement qui porte un chèque du registre : la séquence du journal ne remplace plus le numéro choisi (défaut constaté le 09/10). |
| `account.payment.check_number` | Séquence du journal ou vide | Numéro du chèque du registre dès le brouillon. |
| Validation d'un paiement sortant | — | Refusée si un chèque de portage n'a pas le compte de mandat en contrepartie, ou si un paiement par chèque sur un compte de mandat n'utilise pas un chèque de portage. |
| « Enregistrer un paiement » depuis une facture | Tous les chèques disponibles | Les chèques de portage ne sont pas proposés. |

## 3. Automatismes

* **Remplacement d'un chèque non débité** : le remplaçant reprend le même
  paiement. L'écriture ne change pas, le numéro est remplacé sur le
  paiement, dans le mémo et dans les libellés de l'écriture.
* **Annulation sans remplacement d'un chèque remis** : le paiement est remis
  en brouillon puis annulé (il n'y a plus d'écriture).
* **Chèque débité puis recrédité** : seul l'état du chèque passe à
  « rejeté ». Le recrédit est une ligne de relevé ; le remplacement, un
  nouveau paiement.
* **Encaissement suivi sur tout rapprochement** (19.0.2.0.1) : dès que la
  ligne d'attente du paiement (521203) est entièrement lettrée avec une
  ligne de relevé, le chèque passe « Encaissé », que le rapprochement ait été
  fait par le bouton du module, par la tâche quotidienne ou dans l'écran
  standard de rapprochement bancaire. Si ce rapprochement est défait, le
  chèque redevient « Émis ». Un paiement « payé » parce que la facture est
  soldée ne suffit pas : seul le passage en banque encaisse le chèque.
  Point d'accroche : création et suppression des lettrages
  (`account.partial.reconcile`), sans autre effet sur ceux-ci.
* Inchangés : rapprochement par numéro (bouton, lot, tâche quotidienne),
  lettrage seulement si le montant concorde.

## 4. Vues et menus

* Carnet : type de chèque, bloc « Portage » (mandant, compte de mandat),
  filtres Portage / Carnets propres.
* Chèque : bandeau « Portage », type, montant en lettres, bloc décharge (avec
  alerte), bloc annulation / rejet, boutons **Annuler / remplacer** et
  **Rejet bancaire** (responsables uniquement).
* Liste des chèques : colonnes type et « pour le compte de », lignes en rouge
  pour les chèques rejetés ou au porteur sans décharge ; filtres Portage,
  Barrés, Au porteur, Porteur sans décharge, Annulés ; regroupements par
  mandant et par type.
* Nouveau menu **Comptabilité → Chèques → Chèques du portage**.
* Paiement : champ « Compte de contrepartie » (journaux autorisés), mention
  « Pour le compte de ».
* Journal, onglet *Paiements sortants* : « Contrepartie libre sur les
  paiements ».

## 5. Droits

Le fichier `security/security.xml` existait mais n'était pas chargé par le
manifeste : les groupes n'existaient pas en base. Il est désormais chargé.

| Groupe | Droits |
|---|---|
| Consultation des chèques (nouveau) | Lecture des carnets et du registre |
| Gestion des chèques | + saisie, choix du numéro, rapprochement |
| Responsable chèques | + carnets, annulation, rejet, remplacement |

Les comptables reçoivent automatiquement « Gestion » et les responsables
comptables « Responsable ». Deux règles multi-sociétés sont ajoutées :
chaque société ne voit que les carnets et chèques de ses journaux. Pour que
Karl consulte le registre d'OLA HOLDING, il lui faut l'accès à la société
OLA HOLDING et au groupe « Consultation des chèques ».

## 6. Paramétrage à faire (base de test puis production)

Chez OLA HOLDING :
1. Journal UBA, onglet *Paiements sortants* : cocher « Contrepartie libre
   sur les paiements ». Vérifier le compte 521203 sur la méthode
   « Contrôles ».
2. Carnets : « Portage SOPAI – barré » (9833676, 100 chèques, barré) et
   « Portage SOPAI – au porteur » (9832876, 100 chèques, au porteur), pour
   le compte de SOPAI, compte de mandat 473110 ; puis « Générer les
   chèques ».
3. Impression de chèques : mise en page « Aucune » (Paramètres →
   Comptabilité).

Chez SOPAI :
1. Comptes 473211 (attente) et 473212 (dépôts en transit), actif courant,
   lettrables.
2. Journal MOLA (banque, compte 473210, attente 473211). Méthodes : sortante
   Chèques et sortante Manuel avec compte de paiement 473210 ; entrante
   Manuel avec 473212. Cocher « Contrepartie libre » (salaires, impôts,
   CNSS, dépôts en 585). Pas de carnet : le numéro du chèque d'OLA va dans
   le mémo.

## 7. Tests automatiques

`tests/test_portage.py` rejoue les tests de la note sur une base vierge :

| Test | Vérifie |
|---|---|
| T1 | Deux carnets de 100 chèques, numéros et types conformes |
| T2 | Numéro conservé à la validation même avec la séquence du journal active ; écriture D 473110 / C 521203 |
| T3 | Chèque au porteur : décharge exigée puis levée |
| T4 | Ligne de relevé portant le numéro : chèque encaissé, paiement payé ; idem par l'écran standard, puis retour à « Émis » quand le rapprochement est annulé |
| T5 | Annulation avant validation (9833682 → 9833683), aucune écriture pour le chèque annulé |
| T6 | Rejet après remise (9833691) et remplacement sur le même paiement |
| Contrôles | Contrepartie imposée, chèque propre refusé sur 473110, chèque de portage refusé sur une facture de la société |

T7 (dépôt et miroir SOPAI) et T8 (comparaison avec l'onglet « Chèques
émis ») restent des tests manuels en base de test.
