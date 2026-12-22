# -*- coding: utf-8 -*-
"""Rallume les règles du module que le ménage avait éteintes.

Le ménage des règles béninoises gardait actives celles dont le code figurait
dans une liste écrite à la main. La règle du treizième mois, ajoutée au
fichier de données sans y être inscrite, a été prise pour une règle
étrangère et éteinte à chaque chargement — avec son compte correctement
posé, et sans la moindre erreur. Constaté en production sur la 19.0.42.0.0.

La cause est corrigée : les règles du module se reconnaissent désormais à
leur enregistrement XML. Mais le ménage n'a jamais rallumé quoi que ce soit,
et rien ne garantit qu'un chargement de données relève un `active` mis à
False après coup. Cette migration le fait explicitement, et dit dans le
journal ce qu'elle a trouvé.

Elle ne touche QUE les règles portées par le module sur la structure
béninoise. Les règles étrangères désactivées à dessein le restent, et une
règle écrite par le cabinet n'est pas concernée.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    structure = env.ref('paieBenin.hr_payroll_structure_benin',
                        raise_if_not_found=False)
    if not structure:
        return

    ids_module = env['ir.model.data'].sudo().search([
        ('module', '=', 'paieBenin'),
        ('model', '=', 'hr.salary.rule'),
    ]).mapped('res_id')
    if not ids_module:
        _logger.warning(
            "Aucune règle de paie rattachée au module : rien n'a été "
            "rallumé. La structure béninoise est à vérifier.")
        return

    eteintes = env['hr.salary.rule'].sudo().with_context(
        active_test=False).search([
            ('struct_id', '=', structure.id),
            ('id', 'in', ids_module),
            ('active', '=', False),
        ])
    if not eteintes:
        _logger.info(
            "Règles de paie du module : toutes actives, rien à rallumer.")
        return

    codes = eteintes.mapped('code')
    eteintes.write({'active': True})
    _logger.info(
        "Règles de paie du module rallumées : %s. Elles avaient été prises "
        "pour des règles étrangères par le ménage des règles, dont la liste "
        "de codes n'avait pas suivi.", ", ".join(sorted(codes)))
