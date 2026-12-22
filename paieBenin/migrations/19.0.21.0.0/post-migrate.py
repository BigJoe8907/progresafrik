# -*- coding: utf-8 -*-
"""Prorata d'entrée et de sortie : neutre sur l'existant.

Les bulletins déjà établis — dont ceux qui sont payés — doivent garder
exactement leurs montants. On leur pose donc un prorata de 100 % avant que
le nouveau calcul ne s'applique : leurs lignes ne bougeront pas, même après
un recalcul de feuille.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE hr_payslip
           SET bj_prorata_ratio = 1.0,
               bj_prorata_days = 0.0,
               bj_prorata_ref_days = 0.0
         WHERE bj_prorata_ratio IS NULL
            OR bj_prorata_ratio = 0.0
    """)
    _logger.info("Prorata neutre posé sur %d bulletin(s) existant(s).", cr.rowcount)
