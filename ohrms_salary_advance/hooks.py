# -*- coding: utf-8 -*-
"""Range le menu du module sous les bulletins de paie, juste apres les lots.

Le parent n'est pas ecrit dans le XML : son nom technique change d'une
version d'Odoo a l'autre, et un parent qui manque sa cible empeche le module
de s'installer. paieBenin le retrouve en base, par ce qu'il fait.

Echouer a ranger un menu ne doit pas empecher l'installation : le menu reste
alors sous la racine de la paie, visible et utilisable, et le journal dit
pourquoi.
"""
import logging

_logger = logging.getLogger(__name__)

MENU = 'ohrms_salary_advance.salary_advance_menu_root'
RANG = 1


def ranger_le_menu(env):
    try:
        env['ir.ui.menu']._bj_ranger_avec_les_lots(MENU, apres=RANG)
    except Exception as erreur:            # noqa: BLE001 - voir docstring
        _logger.warning(
            "ohrms_salary_advance : le menu n'a pas pu etre range (%s). Il reste sous "
            "la racine de la paie.", erreur)
