# -*- coding: utf-8 -*-
from odoo import models, fields


class EchelonSalariale(models.Model):
    """Représente la dimension échelon (axe horizontal) de la grille salariale.
    Exemples : Échelon 1, 2, 3, débutant, confirmé, expert, etc.
    """

    _name = 'salary_grid.echelon_salariale'
    # MIGRATION 17 → 19 : _description était absent en v17, obligatoire en v19
    _description = "Échelon salarial"
    _order = 'num_ordre asc'

    name = fields.Char(string="Libellé", required=True)
    code = fields.Char(string="Code", required=True)
    num_ordre = fields.Integer(string="Numéro d'ordre", required=True)

    # Les échelons se regroupent en grades, et c'est le grade qui porte le
    # taux de péréquation. Le stocker sur l'échelon évite un cinquième modèle
    # pour cinq valeurs.
    grade = fields.Selection([
        ('initial', "Initial"),
        ('intermediaire', "Intermédiaire"),
        ('terminal_normal', "Terminal normal"),
        ('terminal_exceptionnel', "Terminal exceptionnel"),
        ('hors_classe', "Hors classe"),
    ], string="Grade")
    perequation = fields.Float(
        string="Péréquation (%)", digits=(5, 2),
        help="Taux de péréquation du grade, tel qu'il figure dans la grille.")

    _code_unique = models.Constraint(
        'UNIQUE(code)',
        "Deux échelons ne peuvent pas porter le même code.",
    )
