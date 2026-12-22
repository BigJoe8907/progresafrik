# PoS New Receipt Design

![Odoo](https://img.shields.io/badge/Odoo-17.0%2B-purple?style=for-the-badge&logo=odoo)
![Python](https://img.shields.io/badge/Python-3.10%2B-blue?style=for-the-badge&logo=python)
![JavaScript](https://img.shields.io/badge/JavaScript-ES6%2B-yellow?style=for-the-badge&logo=javascript)
![XML](https://img.shields.io/badge/XML-View-orange?style=for-the-badge&logo=xml)

## 📝 Description

**PoS New Receipt Design** est une extension avancée pour le Point de Vente Odoo. Ce module a été conçu pour répondre à des besoins spécifiques de personnalisation du ticket de caisse et pour optimiser la gestion des produits de type "Combo" (Packs).

Il transforme l'expérience de vente en automatisant la sélection des packs et en garantissant un affichage clair et conforme (MECEF) sur le ticket client.

---

## ✨ Fonctionnalités Clés

### 🧾 Personnalisation du Ticket (Receipt)

* **Design Épuré & Conforme** : Mise en page revue pour inclure les logos, entêtes, pieds de page et informations légales (IFU, RCCM, NIM MECEF) de manière professionnelle.
* **Caissier Réel** : Affiche le nom du caissier actif (celui qui manipule la caisse) plutôt que l'utilisateur générique connecté au système.
* **Clarté des Prix** :
  * Le **Total HT**, la **TVA** (si applicable) et le **Total TTC** sont clairement séparés et recalculés.
  * Les produits inclus dans un **Pack** s'affichent sans prix ni taxe (inclus dans le prix du pack).

### 📦 Gestion Avancée des Combos (Packs)

* **Prix Forcé sur le Parent** : Le prix du pack est celui défini sur la fiche produit (ex: 28 000 F), quel que soit le prix des composants.
* **Enfants Gratuits** : Les composants du pack sont automatiquement forcés à 0 F pour ne pas fausser le total.
* **Taxes Améliorées** : Ajout de la possibilité de définir des taxes directement sur le produit "Combo" (option non disponible par défaut dans Odoo).
* **Sélection Automatique** :
  * Lors de l'ajout d'un pack au panier, **tous les composants sont sélectionnés automatiquement** (1 de chaque).
  * Aucune fenêtre contextuelle (popup) ne s'ouvre, fluidifiant la vente.
* **Fusion Intelligente** :
  * Si le même pack est ajouté plusieurs fois, **il ne crée pas de nouvelle ligne**.
  * La quantité du pack existant est incrémentée.
  * Les quantités des produits enfants sont **synchronisées** automatiquement.
  * Suppression automatique des lignes orphelines pour garder le panier propre.

---

## 🛠 Installation & Configuration

1. Installez le module via le menu Applications.
2. Le module est de type **Application**, il apparaîtra donc en premier plan.
3. **Configuration des Taxes Combo** :
    * Allez dans *Point de Vente > Produits > Produits*.
    * Ouvrez un produit de type "Combo".
    * Un nouveau champ "Taxes" est désormais visible. Configurez votre TVA ici.

---

## 👤 Auteur & Maintenance

* **Auteur** : Jocha 🦉 - NetPro
* **Entreprise** : NetPro
* **Licence** : LGPL-3

---

*Développé avec ❤️ pour optimiser votre Point de Vente Odoo.*
