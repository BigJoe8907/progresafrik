# Module de Normalisation des Factures (e-MECeF) pour Odoo

Ce module permet d'intégrer la normalisation des factures (e-MECeF) directement dans le processus de facturation standard d'Odoo. Il gère la communication avec l'API de la DGI Bénin pour certifier les factures.

## Fonctionnalités

*   **Normalisation Automatique** : Déclenchée automatiquement lors de la confirmation d'une facture client (*Invoicing > Customers > Invoices*).
*   **Gestion des Taxes** : Mappage intelligent des groupes fiscaux (A, B, C, D, E, F) en fonction des taxes appliquées sur les lignes de facture.
*   **Support Multi-utilisateurs** : N'importe quel utilisateur autorisé (Vendeur, Comptable) peut normaliser une facture. Le système enregistre l'opérateur réel.
*   **Gestion des Avoirs** : Support de la normalisation des factures d'avoir (Remboursements).
*   **QR Code & Sécurité** : Stockage et affichage des éléments de sécurité (NIM, Compteurs, QR Code, Code MECeF) sur la facture.

## Configuration

### 1. Paramètres de la Société
Allez dans *Settings > Users & Companies > Companies* et configurez l'onglet **Normalisation** :

*   **Mode** : `TEST` ou `PRODUCTION` (selon l'environnement).
*   **Token e-MECeF** : Renseignez le jeton fourni par la DGI.
*   **Régime** : Sélectionnez votre régime fiscal (TPS ou RÉEL).
*   **Gestion des Écarts** : Activez si vous souhaitez tolérer de légers écarts de calcul entre Odoo et la DGI (recommandé : 5 FCFA).

### 2. Configuration des Taxes
Assurez-vous que vos taxes Odoo sont correctement configurées pour correspondre aux exigences de la DGI :
*   **Exonéré (A)**
*   **TVA 18% (B)**
*   **Exportation (C)**
*   **TVA 18% (Régime d'exception) (D)**
*   **AIB** : Configurez les taxes AIB (1%, 5%) si nécessaire.

## Utilisation

1.  Créez une facture client standard.
2.  Ajoutez les lignes de produits avec les taxes appropriées.
3.  Cliquez sur **Confirm**.
4.  Le module contacte l'API e-MECeF. Si succès :
    *   La facture passe en statut "Posté".
    *   Les champs de sécurité (QR Code, NIM, etc.) sont remplis.
    *   Un message de confirmation s'affiche.

En cas d'erreur (ex: Token invalide, Taxes incompatibles), un message d'erreur explicite bloquera la confirmation pour vous permettre de corriger.

## Auteur
**Jocha 🦉 - NetPro Consulting**
