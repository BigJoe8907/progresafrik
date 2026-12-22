# -*- coding: utf-8 -*-
"""Suppression du paramétrage AIB par défaut sur la fiche tiers.

À partir de la version 19.0.19.0.0, la retenue AIB se gère
exclusivement au niveau de chaque facture fournisseur via le nouvel
interrupteur « Appliquer la retenue AIB » (champ
``apply_aib_withholding`` sur account.move). Le champ
``default_aib_payment_tax_id`` et la vue héritée « Fichier EDI » sur
res.partner sont donc retirés du code et nettoyés en base.
"""


def migrate(cr, version):
    # Ne s'exécute que lors d'une montée de version (pas à l'install).
    if not version:
        return

    # 1) Supprimer la colonne par défaut AIB sur res_partner si présente
    cr.execute(
        "ALTER TABLE res_partner "
        "DROP COLUMN IF EXISTS default_aib_payment_tax_id"
    )

    # 2) Nettoyer la vue héritée « Fichier EDI » sur la fiche tiers
    cr.execute("""
        DELETE FROM ir_ui_view
        WHERE id IN (
            SELECT res_id FROM ir_model_data
             WHERE module = 'edi_fichier'
               AND model = 'ir.ui.view'
               AND name = 'view_partner_form_aib_default'
        )
    """)
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'edi_fichier'
           AND model = 'ir.ui.view'
           AND name = 'view_partner_form_aib_default'
    """)

    # 3) Pré-activer le nouvel interrupteur sur les factures qui ont
    #    déjà une taxe AIB renseignée ou une retenue déjà comptabilisée,
    #    pour préserver le comportement antérieur lors de la mise à jour.
    cr.execute("""
        UPDATE account_move
           SET apply_aib_withholding = TRUE
         WHERE COALESCE(apply_aib_withholding, FALSE) = FALSE
           AND (aib_payment_tax_id IS NOT NULL
                OR COALESCE(aib_payment_processed, FALSE) = TRUE)
    """)
