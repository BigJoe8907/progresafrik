# Réponse SOPAI « Trésorerie Odoo » : note interne pour Henri

**Ne pas transmettre au client.** Projet préparé le 20/12/2026. Rien n'a été envoyé.

- Document client : `NetPro_Reponse_SOPAI_Plan_de_tresorerie_projet.docx` (12 pages, même dossier).
- Champs à compléter : surlignés en jaune, avec le texte « [à compléter] ».
- Avant envoi : retirer la mention « PROJET – pour relecture » de l'en-tête et mettre à jour la ligne « Version » de la page de garde.
- Format : j'ai choisi Word, car le cahier est arrivé en Word et il faut chiffrer puis envoyer par courriel. Une version en document partageable est possible si tu préfères.

## Points à trancher

1. **Facturation du lot 1.** Le cahier demande le chiffrage « avant tout développement », mais le lot 1 est déjà développé. Le document le présente comme « réalisé par anticipation », avec sa propre ligne de chiffrage, et précise que rien ne sera installé sans accord ni recette. À décider : le facturer comme les autres lots, l'inclure dans la mise en service ou faire un geste commercial. Ma suggestion : le chiffrer normalement et faire dépendre sa facturation de la recette.

2. **Écart avec le « tableur Odoo ».** Le cahier envisageait une première version dans le tableur. Le §3.1 explique pourquoi on a choisi une application dédiée (règles de non-double compte, gel du lundi, droits et traçabilité). Le tableur Odoo est installé en production (`spreadsheet_edition`), donc le tableau croisé des flux peut y être inséré. **À vérifier en base de test** une fois l'application installée, avant d'envoyer cette phrase.

3. **Lot 3 ajouté au brief : paie, obligations sociales et fiscales, achats courants.** Ce lot ne figurait pas dans la liste des lots suivants qu'on m'a transmise, mais le cahier l'exige (tableau « Décaissements »). Le lot 1 ne le calcule pas. Tu peux le garder, le fusionner avec un autre lot ou le retirer. **L'ordre des lots 2 à 7** est aussi une proposition à valider.

4. **Recette : les cas 2 et 7 ne sont couverts qu'en partie par le lot 1.** L'alerte s'affiche dans le plan, mais elle n'est pas envoyée au RAF ni à la direction ; c'est l'objet du lot 2. Si la direction veut les 8 cas couverts à 100 % dès la mise en service, il faut livrer le lot 2 avant celle-ci.

5. **Accès du commissaire aux comptes.** Le brief le traitait comme un lot à part. Comme le profil « lecture seule » existe déjà dans le lot 1, le document le range dans le paramétrage de la mise en service. À confirmer.

6. **Planning.** Les durées S1 à S5 sont une proposition à valider : démonstration en S1, recette en S2, mise en service le lundi de S3, deux lundis de fonctionnement en parallèle. Attention à la période des fêtes si l'accord tombe fin décembre. Les dates restent à compléter.

7. **Chiffrage.** Toutes les charges, tous les montants et tous les délais sont à compléter, ainsi que la TVA, la validité de l'offre, les modalités de paiement, la garantie, la référence, la date d'envoi et tes coordonnées.

8. **Identité et destinataire.** Le document indique « Henri OKE, consultant Odoo » (le manifeste porte « OKE Henri ») et « Direction générale de la SOPAI ». À ajuster.

9. **Circuit de validation de la direction.** L'autovalidation est interdite, y compris pour la direction. Il faut donc au moins deux utilisateurs dans le groupe Direction pour qu'une saisie préparée par l'un soit validée par l'autre. Le document le demande ; les noms sont à obtenir auprès de la SOPAI.

## Constats de données à valider avant envoi

Ces constats ont été relevés en lecture seule sur la production le 20/12/2026, pour SOPAI (société 1). Plusieurs diffèrent du brief.

| Constat | Brief | Relevé en production |
|---|---|---|
| Derniers relevés importés | « arrêtés au 31/08 » | Banque Atlantique et BOA au 31/08, **UBA au 30/10**, Mobile Money MTN au 16/07, Moov au 16/07 et au 14/07 |
| Lignes de relevé non rapprochées | – | Banque Atlantique : 5 (avril à août) ; UBA : 2 (octobre) ; caisses : environ 1 000 |
| Paiements sortants UBA en attente (52114000002) | – | −13,1 M (447 lignes, jusqu'au 15/12) |
| 521003 partagé | oui | Mobile Money (MTN), MOOV MONEY et Chèque (Banque Atlantique) ; 19,17 M non lettrés, 1 072 lignes |
| 5850000000 non lettrable | oui | confirmé ; **solde créditeur de 26,24 M** (4 506 lignes). 585001 « Liquidity Transfer » est lettrable (−1,01 M) |
| BC « à facturer » | ≈ 480 | **483**, dont 454 commandés avant le 21/09/2026 (plus de 90 jours) |
| **Nouveau : caisses négatives** | – | 5711010000 « Caisse superette/recette » à −45,6 M ; 5711102001 à −3,27 M. La famille « caisse superette » prise dans son ensemble est positive (environ +13,9 M), ce qui laisse penser que recettes et versements sont imputés sur des comptes différents. À analyser avant d'initialiser les comptes du plan. |
| **Nouveau : Bank of Africa** | absente du cahier | solde de 1,03 M au 31/08 ; à inclure ou non dans la trésorerie totale |
| **Nouveau : libellé du compte UBA** | – | le journal BANQUE UBA mouvemente le compte 5211400000, libellé « BANQUE ATLANTIQUE (copie) » ; à renommer |
| Journaux sans mouvement | – | Ecobank, Continental Bank, BIIC |

À décider : faut-il donner les montants au client (ce sont ses propres données) ou rester qualitatif ?

## Point technique (hors document client)

- **Risque de double compte pour la paie et les impôts dans le lot 1.**
  - Une dépense récurrente n'est remplacée que par une facture ou un reçu fournisseur comptabilisé du même tiers (`_facture_de_la_periode`).
  - Une paie ou une déclaration fiscale ne produit pas de facture fournisseur. Un modèle récurrent « Salaires » ou « CNSS » resterait donc prévu après le paiement : l'échéance passée serait ramenée à aujourd'hui, alors que le paiement figure déjà dans le réalisé.
  - C'est pourquoi le document indique, pour le lot 1, des **saisies validées puis rapprochées** de l'écriture de paie.
  - À dire au RAF pendant la formation. Il faudra peut-être aussi un garde-fou dans le code, par exemple un remplacement par n'importe quelle écriture comptabilisée sur les comptes de charge choisis.
- **Base de test.** `plan_tresorerie` est sur `origin/staging` (commit 80d9dd5, version 19.0.1.0.0) mais **n'est pas installé** sur l'instance de test. Il faut l'installer (Apps) et idéalement rafraîchir les données avant la démonstration. La branche locale `staging` est en retard sur `origin/staging`.
- **Achats directs.** `avance_achat` est installé en production (19.0.5.3.0), donc la source « achats directs » sera active dès l'installation.
