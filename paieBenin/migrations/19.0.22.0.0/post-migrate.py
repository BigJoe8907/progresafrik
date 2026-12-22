# -*- coding: utf-8 -*-
"""Bornes du prorata : rien ne change sur les bulletins déjà établis."""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE hr_payslip
           SET bj_prorata_ratio = 1.0
         WHERE bj_prorata_ratio IS NULL
            OR bj_prorata_ratio = 0.0
    """)
    _logger.info("Prorata neutre confirmé sur %d bulletin(s).", cr.rowcount)
