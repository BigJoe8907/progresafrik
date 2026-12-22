# -*- coding: utf-8 -*-
"""L'atelier (sopai_atelier_id) se définit désormais sur la CATÉGORIE de
produits ; le champ du produit devient un related stocké. Avant la mise à
jour (qui recalculerait les produits depuis des catégories vides et perdrait
les valeurs saisies), on recopie les ateliers des produits vers leurs
catégories : pour chaque catégorie, l'atelier le plus fréquent parmi ses
produits."""


def migrate(cr, version):
    # La colonne n'existe pas encore sur product_category : on la crée pour
    # que l'ORM la conserve (avec ses valeurs) lors du chargement du module.
    cr.execute("""
        ALTER TABLE product_category
        ADD COLUMN IF NOT EXISTS sopai_atelier_id integer
    """)
    # Colonne produit présente ? (sécurité si migration rejouée)
    cr.execute("""
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'product_template'
          AND column_name = 'sopai_atelier_id'
    """)
    if not cr.fetchone():
        return
    # Atelier le plus fréquent par catégorie, sans écraser une valeur déjà
    # définie sur la catégorie.
    cr.execute("""
        UPDATE product_category c
        SET sopai_atelier_id = sub.wh
        FROM (
            SELECT DISTINCT ON (categ_id) categ_id,
                   sopai_atelier_id AS wh
            FROM product_template
            WHERE sopai_atelier_id IS NOT NULL
            GROUP BY categ_id, sopai_atelier_id
            ORDER BY categ_id, COUNT(*) DESC
        ) sub
        WHERE c.id = sub.categ_id
          AND c.sopai_atelier_id IS NULL
    """)
