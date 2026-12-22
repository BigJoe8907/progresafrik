# -*- coding: utf-8 -*-
"""Pose la liste des banques du Bénin à l'installation.

Le module est neutre : il ne suppose aucune banque en particulier. Il se
contente de créer, une fois, les établissements agréés au Bénin, pour que
la RH n'ait pas à les saisir avant de renseigner le premier compte d'un
salarié.

Rien n'est écrasé : une banque dont quelqu'un a déjà choisi le nom n'est
pas touchée.
"""
import logging

_logger = logging.getLogger(__name__)

# Les banques du Bénin, par leur code RIB.
#
# Un RIB béninois s'écrit BJ + code banque (3) + guichet (5) + compte (12)
# + clé (2) : les trois chiffres qui suivent BJ désignent la banque. Les
# codes viennent de la liste des établissements agréés dans l'UMOA.
BANQUES = [
    ("BJ058", "Orabank Bénin"),
    ("BJ061", "Bank of Africa Bénin (BOA)"),
    ("BJ062", "Ecobank Bénin"),
    ("BJ067", "United Bank for Africa Bénin (UBA)"),
    ("BJ099", "NSIA Banque Bénin"),
    ("BJ104", "Société Générale Bénin (SGB)"),
    ("BJ107", "BSIC Bénin — Banque Sahélo-Saharienne"),
    ("BJ115", "Banque Atlantique Bénin"),
    ("BJ157", "BGFIBank Bénin"),
    ("BJ177", "CBAO Groupe Attijariwafa Bank"),
    ("BJ184", "BANGE Bank Bénin"),
    ("BJ185", "Banque Internationale pour l'Industrie et le Commerce (BIIC)"),
    ("BJ199", "SONIBANK Bénin"),
    ("BJ212", "Coris Bank International Bénin"),
]

# Les noms posés par une version précédente, faute de mieux. On les remplace,
# mais on ne touche pas à un nom que quelqu'un aurait saisi entre-temps.
PLACEHOLDER = "— à renommer"


def creer_les_banques(env):
    """Une banque par code, créée ou renommée, jamais écrasée."""
    Banque = env['res.bank'].sudo()
    creees, renommees = [], []
    for code, nom in BANQUES:
        existante = Banque.search([('bic', '=', code)], limit=1)
        if not existante:
            Banque.create({'name': nom, 'bic': code})
            creees.append("%s %s" % (code, nom))
        elif PLACEHOLDER in (existante.name or ""):
            existante.name = nom
            renommees.append("%s %s" % (code, nom))
    if creees:
        _logger.info("ordre_virement : %d banque(s) créée(s) — %s.",
                     len(creees), " ; ".join(creees))
    if renommees:
        _logger.info("ordre_virement : %d banque(s) renommée(s) — %s.",
                     len(renommees), " ; ".join(renommees))
