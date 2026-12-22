approvals_purchase_bypass
=========================

But: Permet de contourner la levée d'erreur quand la création de demandes de prix (RFQ) échoue parce que des lignes produit n'ont pas de fournisseur. Au lieu d'échouer, l'action ouvre le formulaire de `purchase.order` prérempli avec les lignes et, si présent sur la demande d'approbation, le fournisseur par défaut.

Principales modifications
- Ajout de `purchase_order_ids` (One2many) et `purchase_order_count` (Integer, stocké) sur `approval.request`.
- Ajout de `approval_request_id` (Many2one) sur `purchase.order` pour relier les commandes à la demande d'approbation.
- Interception de l'erreur liée au fournisseur lors de `action_create_purchase_orders` et redirection vers le formulaire PO avec `default_order_line`, `default_partner_id` et `default_approval_request_id` dans le contexte.
- Ajout de `action_open_purchase_orders` sur `approval.request` pour afficher les POs filtrés par fournisseur/produit.

Contraintes
- AUCUN fournisseur n'est créé automatiquement par le module.
- Le compteur `purchase_order_count` est stocké et mis à jour via la relation; un redémarrage / mise à jour du module est nécessaire pour que les vues prennent effet.

Installation et test
1. Redémarrez votre instance Odoo.
2. Mettez à jour/installez le module `approvals_purchase_bypass` (exécuter depuis la racine d'Odoo):

```bash
./odoo-bin -d <votre_db> -u approvals_purchase_bypass
```

3. Scénario de test:
- Ouvrez une `approval.request` de type `purchase` et cliquez sur "Create RFQ's".
- Si la création échoue à cause d'un fournisseur manquant, le module ouvre le formulaire PO prérempli; créez la commande.
- Après création de la PO, le champ `purchase_order_count` doit augmenter et le bouton "Create RFQ's" devient invisible (condition `purchase_order_count > 0`).

Améliorations possibles
- Pré-sélectionner automatiquement `selected_seller_id` sur les lignes PO correspondant au fournisseur choisi.
- Ajouter un champ statique dans la vue si nécessaire.

Support
- Fichier principal modifié: [approvals_purchase_bypass/models/approval_request_bypass.py](approvals_purchase_bypass/models/approval_request_bypass.py)

