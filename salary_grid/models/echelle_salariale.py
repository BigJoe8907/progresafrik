# -*- coding: utf-8 -*-
from odoo import api, fields, models


class EchelleSalariale(models.Model):
    """Échelle à l'intérieur d'une catégorie : A1, A2, A3, B1…

    La grille béninoise a trois niveaux, pas deux. La catégorie (A à E) dit
    le niveau de qualification exigé ; l'échelle (A1 à D3) est la colonne
    réelle de la grille ; l'échelon (1 à 12) en est la ligne. Confondre
    catégorie et échelle — ce que fait un champ texte libre du genre
    « catégorie E, échelon 2 » — rend impossible de retrouver un salaire.
    """

    _name = 'salary_grid.echelle_salariale'
    _description = "Échelle salariale"
    _order = 'num_ordre asc'

    name = fields.Char(string="Libellé", required=True)
    code = fields.Char(string="Code", required=True)
    num_ordre = fields.Integer(string="Numéro d'ordre", required=True)

    categorie_id = fields.Many2one(
        comodel_name='salary_grid.categorie_salariale',
        string="Catégorie", required=True, ondelete='cascade')

    grille_ids = fields.One2many(
        comodel_name='salary_grid.grille_salaire',
        inverse_name='echelle_id', string="Cases de la grille")

    _code_unique = models.Constraint(
        'UNIQUE(code)',
        "Deux échelles ne peuvent pas porter le même code.",
    )

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for echelle in self:
            echelle.display_name = "%s — %s" % (echelle.code, echelle.name) \
                if echelle.name else echelle.code
