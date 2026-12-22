# -*- coding: utf-8 -*-
"""Migration vers 19.0.16.0.0.

Le barème des avantages en nature n'était créé qu'à l'installation du
module et à la création d'une société. Une mise à jour ne déclenchait ni
l'un ni l'autre : les sociétés déjà en place se retrouvaient avec un
tableau vide dans les paramètres, et aucun forfait applicable.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    companies = env['res.company'].sudo().search([])
    companies._bj_ensure_avantage_forfaits()
    _logger.info("Barème des avantages en nature vérifié sur %d société(s).",
                 len(companies))
