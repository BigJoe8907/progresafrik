# -*- coding: utf-8 -*-
from odoo import api, fields, models


class CategorieSalariale(models.Model):
    """Représente la dimension catégorie (axe vertical) de la grille salariale.
    Exemples : Catégorie A, B, C, Cadre, Agent de maîtrise, etc.
    """

    _name = 'salary_grid.categorie_salariale'
    _description = "Catégorie salariale"
    _order = 'num_ordre asc'

    name = fields.Char(string="Libellé", required=True)
    code = fields.Char(string="Code", required=True)
    num_ordre = fields.Integer(string="Numéro d'ordre", required=True)

    fonction = fields.Char(
        string="Nature des emplois",
        help="Ce que la catégorie recouvre. Exemple : « Conception et Direction ».")
    niveau_requis = fields.Text(
        string="Niveau requis",
        help="Diplômes et qualifications attendus pour la catégorie.")

    echelle_ids = fields.One2many(
        comodel_name='salary_grid.echelle_salariale',
        inverse_name='categorie_id', string="Échelles")
    echelle_count = fields.Integer(
        string="Nombre d'échelles", compute='_compute_echelle_count')

    _code_unique = models.Constraint(
        'UNIQUE(code)',
        "Deux catégories ne peuvent pas porter le même code.",
    )

    @api.depends('echelle_ids')
    def _compute_echelle_count(self):
        for categorie in self:
            categorie.echelle_count = len(categorie.echelle_ids)

    @api.depends('code', 'fonction')
    def _compute_display_name(self):
        for categorie in self:
            categorie.display_name = "Catégorie %s — %s" % (
                categorie.code, categorie.fonction or categorie.name)
