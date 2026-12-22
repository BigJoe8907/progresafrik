# -*- coding: utf-8 -*-
from odoo import fields, models


class AvanceAchatNature(models.Model):
    _name = 'avance.achat.nature'
    _description = "Nature d'achat direct"
    _order = 'sequence, name'

    name = fields.Char(string="Nature", required=True, translate=True)
    sequence = fields.Integer(default=10)
    code = fields.Char(string="Code")
    description = fields.Text(string="Description")
    is_recurrent_allowed = fields.Boolean(
        string="Achat recurrent tolere", default=False,
        help="Par defaut, un achat direct repete sur une nature donnee est "
             "signale : le cash est un mode de reglement exceptionnel, pas "
             "une categorie economique d'achat. Cocher uniquement pour les "
             "natures dont le circuit fournisseur classique est reellement "
             "inapplicable (denrees fraiches de marche).")
    active = fields.Boolean(default=True)
