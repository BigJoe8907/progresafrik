# -*- coding: utf-8 -*-
"""Retire le suffixe « 13ème / 14ème Mois » des lots et bulletins existants.

Le marqueur distinguait deux lots portant la même période et la même
structure, du temps où la gratification faisait bulletin à part. Il n'y a
plus qu'un lot par mois : le bulletin d'octobre porte le salaire, les primes,
les retenues ET la gratification.

Le garder reviendrait à remettre au salarié une « Fiche de paie - octobre
2026 - 13ème Mois » qui est en réalité sa paie d'octobre entière. Il
pourrait y lire qu'il s'agit d'un document à part — précisément ce que la
refonte a supprimé.

Le nom ne se recalcule pas tout seul : il est stocké, et le marqueur y a été
écrit une fois pour toutes. On nettoie donc l'existant ici.

Ce qui n'est pas touché : la case « 13ème mois » du lot, qui reste ce qui
déclenche la ligne, et tout nom qui ne porte pas le marqueur.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

MARQUEURS = ("13ème Mois", "14ème Mois")


def migrate(cr, version):
    if not version:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    Run = env['hr.payslip.run']
    domaine = ['|', ('name', 'like', MARQUEURS[0]),
               ('name', 'like', MARQUEURS[1])]

    for modele, etiquette in (('hr.payslip.run', 'lot(s) de paie'),
                              ('hr.payslip', 'bulletin(s)')):
        nettoyes = 0
        for record in env[modele].sudo().search(domaine):
            propre = Run._bj_strip_marker(record.name)
            # Un nom qui ne serait QUE le marqueur se viderait : on le laisse
            # plutôt que de rendre un enregistrement anonyme.
            if propre and propre != record.name:
                record.name = propre
                nettoyes += 1
        if nettoyes:
            _logger.info(
                "Suffixe « 13ème/14ème Mois » retiré de %d %s : la "
                "gratification est une ligne du bulletin du mois, et non "
                "un document distinct.", nettoyes, etiquette)
        else:
            _logger.info("Aucun %s ne portait le suffixe.", etiquette)
