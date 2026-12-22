# -*- coding: utf-8 -*-
"""Nettoyage des anciens champs et vues IFU.

Lors des versions précédentes, le module ajoutait un champ « edi_ifu »
sur res.partner et res.company, ainsi que deux vues héritées pour
l'afficher. Ces éléments ont été retirés au profit du champ natif
« vat » (Numéro de TVA). Ce script de migration supprime les
artefacts résiduels en base.
"""


def migrate(cr, version):
    # Ne s'exécute que lors d'une montée de version (pas à l'install).
    if not version:
        return

    # 1) Supprimer les anciennes colonnes edi_ifu si encore présentes
    cr.execute("ALTER TABLE res_partner DROP COLUMN IF EXISTS edi_ifu")
    cr.execute("ALTER TABLE res_company DROP COLUMN IF EXISTS edi_ifu")

    # 2) Nettoyer les vues héritées et leurs ir.model.data correspondants
    cr.execute("""
        DELETE FROM ir_ui_view
        WHERE id IN (
            SELECT res_id FROM ir_model_data
             WHERE module = 'edi_fichier'
               AND model = 'ir.ui.view'
               AND name IN ('view_partner_form_edi_ifu',
                            'view_company_form_edi_ifu')
        )
    """)
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'edi_fichier'
           AND model = 'ir.ui.view'
           AND name IN ('view_partner_form_edi_ifu',
                        'view_company_form_edi_ifu')
    """)
