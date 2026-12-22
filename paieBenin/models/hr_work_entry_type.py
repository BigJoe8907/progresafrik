# -*- coding: utf-8 -*-
from odoo import fields, models


class HrWorkEntryType(models.Model):
    _inherit = 'hr.work.entry.type'

    # Porté par le type de prestation et non par le type de congé : une
    # absence n'atteint le bulletin qu'à travers sa prestation. Tant qu'un
    # type de congé pointe vers un seul type de prestation, le traitement
    # CNSS est univoque.
    bj_cnss_assimile = fields.Boolean(
        string="Assimilé à du travail effectif (CNSS)",
        help="Coché, les jours de cette prestation sont déclarés à la CNSS "
             "comme jours assimilés à du travail effectif (congés payés, par "
             "exemple). Décoché, une absence ne compte ni en jours travaillés "
             "ni en jours assimilés.")
