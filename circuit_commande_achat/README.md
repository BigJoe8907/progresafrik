# Circuit des commandes fournisseurs

Préparation par l'acheteur, contrôle Achats-Stocks, approbation de la
Direction : une commande fournisseur n'est confirmée, et ne peut être
transmise comme bon de commande, qu'à l'issue de ce circuit. Activable par
société.

Le module s'appuie sur le moteur de circuits d'approbation déjà installé
(`xf_approval_route_base` / `xf_approval_route_purchase`). Il en garde la
configuration (circuits, étapes, rôles) et en corrige le comportement :

| Moteur d'origine | Avec le module |
|---|---|
| Le circuit est choisi à la main par l'acheteur | Le circuit de la société s'applique d'office |
| Un circuit sans étape applicable confirme directement la commande | Soumission refusée |
| Une étape peut être approuvée avant la précédente | Étapes strictement dans l'ordre |
| Un rôle « décisif » valide toutes les étapes restantes, contrôle compris | Sans effet sur les commandes |
| La commande reste modifiable pendant l'approbation | Fournisseur, lignes, quantités, prix et conditions figés |
| Commande approuvée modifiable si la société ne verrouille pas | Toujours verrouillée ; seul un responsable Achats déverrouille |
| Rejet = état « Rejetée » sans issue | Renvoi en correction (motif) ou refus (annulation, motif) |
| Étapes et décisions modifiables par tout utilisateur interne | Écrites par le module seul |
| Message en anglais, aucune activité | Activité à chaque étape, messages en français |

Tous ces contrôles sont faits par le serveur : ils tiennent aussi face à un
appel direct (RPC), pas seulement dans l'interface.

## Circuit

1. **Préparation** (acheteur) : demande de prix en brouillon. L'envoi au
   fournisseur pour négociation reste possible ; le document indique qu'il
   ne constitue pas un bon de commande.
2. **Soumettre au contrôle** : la commande passe « À approuver » et devient
   non modifiable. Une activité « Contrôle de commande fournisseur » est
   créée pour le contrôleur.
3. **Contrôle** : « Valider le contrôle » ou « Renvoyer en correction »
   (motif obligatoire, retour en préparation, activité de correction pour
   l'acheteur ; la soumission suivante repasse par toutes les étapes).
4. **Approbation** (dernière étape) : « Approuver la commande » (confirmation
   immédiate, réception créée, commande verrouillée, alertes achats, activité
   « Transmettre au fournisseur » pour l'acheteur), « Renvoyer en correction »
   ou « Refuser » (annulation, motif obligatoire).
5. **Transmission** : l'envoi du bon de commande par e-mail est daté et
   attribué.

Séparation des fonctions :

* ni l'auteur de la soumission ni l'acheteur de la commande ne décident ;
* une même personne ne décide qu'une fois par cycle (pas de contrôle puis
  approbation par la même personne) ;
* si une étape ne peut être tranchée par personne d'autre, la soumission est
  refusée avec un message explicite (plutôt qu'une commande bloquée).

Avant la décision finale, l'auteur de la soumission ou l'acheteur peut
« Retirer la soumission » : la commande revient en préparation et le circuit
repartira de la première étape.

Les commandes ne peuvent être créées, dupliquées ou passées « Bon de commande »
qu'en suivant le circuit. Le circuit ne peut pas être désactivé tant que des
commandes attendent une décision.

Onglet **Circuit de validation** : soumise / contrôlée / approuvée /
transmise (par, le), renvois en correction, motif de refus. Menu **Achats >
Commandes > Contrôle et approbation** (filtre « Ma décision attendue ») ;
filtres « À contrôler », « À approuver », « En correction » et regroupement
par étape dans les demandes de prix.

## Achats directs

Quand le circuit est activé sur la société :

* motifs « Urgence », « Indisponibilité » et « Autre » : les précisions sont
  obligatoires à la soumission ;
* les articles pour lesquels un fournisseur est référencé sont signalés
  (bandeau et message) : ils s'achètent normalement par commande ;
* les étapes du circuit des achats directs sont franchies dans l'ordre ;
* le demandeur ne décide d'aucune étape de sa demande (sauf administrateur du
  module Achats directs).

## Configuration

1. **Approbations > Rôles** : « Contrôle Achats-Stocks » (le contrôleur) et le
   rôle de la Direction.
2. **Circuit des commandes** (modèle Bon de commande) :
   * séquence 10 « Contrôle Achats-Stocks », rôle contrôle, type « un » ;
   * séquence 20 « Approbation Direction générale », rôle Direction, type
     « un ».

   Toutes les étapes sauf la dernière sont des contrôles ; la dernière
   confirme la commande.
3. **Achats > Configuration > Paramètres** : cocher « Circuit des commandes
   fournisseurs » et choisir le circuit.
4. **Circuit des achats directs** (modèle Demande d'achat direct) : ajouter
   avant l'étape Direction une étape « Contrôle Achats-Stocks » avec la
   condition personnalisée `result = self.reason != 'denree_fraiche'`.

### Droits

| Personne | Droits |
|---|---|
| Acheteur | Achats : Utilisateur. Aucun rôle d'approbation. Ni administrateur Inventaire, ni approbateur du module Approbations. |
| Contrôleur Achats-Stocks | Achats : Utilisateur (consulter et décider), Inventaire : Utilisateur. Membre du seul rôle de contrôle. |
| Direction | Achats : Administrateur. Membre du rôle Direction. |

Achats : Administrateur permet de déverrouiller une commande approuvée :
le réserver à la Direction. Les groupes de gestion des circuits
d'approbation (utilisateur / responsable des circuits) restent réservés aux
administrateurs.

## Mise en service

Les commandes déjà « À approuver » gardent les étapes générées avant
l'activation : les faire approuver ou renvoyer avant de basculer.
