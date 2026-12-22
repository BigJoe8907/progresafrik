# -*- coding: utf-8 -*-
"""L'étape « Soumis (direction) » disparaît : le traitement d'invendus est
validé en une seule fois depuis le brouillon. Les traitements restés en attente
repassent en brouillon (la direction n'a plus qu'à cliquer « Valider les
invendus ») et les activités de validation devenues sans objet sont
supprimées."""


def migrate(cr, version):
    cr.execute("""
        UPDATE sopai_invendus_treatment
        SET state = 'draft'
        WHERE state = 'submitted'
    """)
    cr.execute("""
        DELETE FROM mail_activity
        WHERE summary = 'Invendus à valider (direction)'
          AND res_model_id = (
              SELECT id FROM ir_model WHERE model = 'sopai.invendus.treatment')
    """)
