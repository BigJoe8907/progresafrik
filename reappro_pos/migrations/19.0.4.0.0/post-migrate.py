# -*- coding: utf-8 -*-
"""Passe l'actualisation du stock a cinq minutes.

Le fichier de donnees des taches planifiees est en `noupdate`, pour ne pas
ecraser les horaires que l'utilisateur a regles lui-meme. La cadence de
l'actualisation, elle, doit changer : quotidienne, elle laissait le statut
« A commander » et l'urgence se perimer toute une journee entre deux
recalculs. On ne touche qu'a cette tache, et seulement si elle est restee
sur son reglage d'origine d'un jour.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        SELECT c.id, c.interval_number, c.interval_type
          FROM ir_cron c
          JOIN ir_model_data d
            ON d.model = 'ir.cron' AND d.res_id = c.id
         WHERE d.module = 'reappro_pos'
           AND d.name = 'cron_reappro_refresh_stock'
    """)
    row = cr.fetchone()
    if not row:
        return
    cron_id, number, unit = row
    if (number, unit) != (1, 'days'):
        _logger.info(
            "reappro_pos : cadence d'actualisation laissee a %s %s, "
            "reglee a la main", number, unit)
        return
    cr.execute("""
        UPDATE ir_cron
           SET interval_number = 5, interval_type = 'minutes'
         WHERE id = %s
    """, (cron_id,))
    _logger.info(
        "reappro_pos : actualisation du stock passee a 5 minutes")
