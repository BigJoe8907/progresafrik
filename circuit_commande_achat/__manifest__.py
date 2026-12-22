# -*- coding: utf-8 -*-
{
    'name': "Circuit des commandes fournisseurs",
    'summary': "Préparation, contrôle et approbation des commandes "
               "fournisseurs avant tout engagement envers le fournisseur",
    'description': """
Circuit des commandes fournisseurs
==================================

Matérialise dans Odoo la chaîne de responsabilité d'une commande
fournisseur : l'acheteur prépare, le contrôleur Achats-Stocks contrôle, la
Direction approuve ; la commande n'est confirmée qu'à l'issue de
l'approbation.

S'appuie sur le moteur de circuits d'approbation déjà installé (étapes,
rôles, approbateurs) et le rend strict. Activable **par société**.

Commande fournisseur
--------------------
* **Préparation** : la commande reste une demande de prix (brouillon ou
  envoyée). L'acheteur peut l'envoyer au fournisseur pour négocier ; le
  document précise alors qu'il ne vaut pas commande.
* **Soumettre au contrôle** : le circuit configuré sur la société est
  appliqué d'office. La commande passe « À approuver » et devient
  **non modifiable** (fournisseur, lignes, quantités, prix, conditions).
* **Étapes strictement séquentielles** : seul l'approbateur de l'étape en
  cours peut décider ; ni l'auteur de la soumission ni l'acheteur ne
  décident, et une même personne ne décide qu'une fois par cycle. Une
  validation « décisive » ne court-circuite plus les étapes.
* **Contrôles côté serveur** : étapes, décisions, traçabilité et passage en
  bon de commande ne s'écrivent que par le circuit, y compris face à un
  appel direct (RPC).
* **Renvoyer en correction** (motif obligatoire) : retour en préparation,
  activité de correction pour l'acheteur ; la soumission suivante repasse
  par toutes les étapes.
* **Refuser** (dernière étape, motif obligatoire) : la commande est annulée.
* L'**approbation finale confirme** la commande et la **verrouille** (seul
  un responsable Achats la déverrouille) ; l'acheteur la transmet ensuite au
  fournisseur.
* Traçabilité : soumise, contrôlée, approuvée, transmise (par / le),
  renvois en correction, messages en français dans le fil de discussion.
* Une activité est créée à chaque étape pour le ou les décideurs ; filtres
  « Ma décision attendue », « À contrôler », « À approuver »,
  « En correction » et menu dédié.

Achats directs
--------------
* Motif « Urgence », « Indisponibilité » ou « Autre » : précisions
  obligatoires à la soumission.
* Signalement des articles habituellement achetés par commande
  fournisseur (fournisseur référencé sur l'article).
* Étapes du circuit strictement séquentielles (le contrôle prévu avant
  l'approbation ne peut pas être sauté).
""",
    'author': "OKE Henri",
    'category': 'Inventory/Purchase',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': [
        'purchase',
        'xf_approval_route_purchase',
        'approval_route_achat_direct',
    ],
    'data': [
        'security/ir.model.access.csv',
        'data/mail_activity_type_data.xml',
        'wizard/circuit_decision_wizard_views.xml',
        'views/purchase_order_views.xml',
        'views/res_config_settings_views.xml',
        'views/avance_achat_views.xml',
        'report/purchase_report_templates.xml',
    ],
    'installable': True,
    'application': False,
}
