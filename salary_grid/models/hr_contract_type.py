# -*- coding: utf-8 -*-
from odoo import fields, models


class HrContractType(models.Model):
    """Extension du type de contrat pour y associer des grilles salariales."""

    _inherit = 'hr.contract.type'

    grilles_salaire = fields.Many2many(
        comodel_name='salary_grid.grille_salaire',
        # Même table de relation que dans grille_salaire.py (relation bidirectionnelle)
        relation='model_grille_to_typecontrat',
        string='Grilles salariales',
        help="Grilles salariales disponibles pour ce type de contrat")
