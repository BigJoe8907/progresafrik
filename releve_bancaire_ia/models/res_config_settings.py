# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    releve_ia_cle_api = fields.Char(
        string="Cle API Anthropic",
        config_parameter='releve_bancaire_ia.cle_api',
        help="Utilisee uniquement pour les scans, photos et formats inconnus. "
             "Les PDF texte sont lus localement, sans appel externe.")
    releve_ia_modele = fields.Char(
        string="Modele",
        config_parameter='releve_bancaire_ia.modele',
        default='claude-opus-5')
    releve_ia_effort = fields.Selection([
        ('low', "Faible"),
        ('medium', "Moyen"),
        ('high', "Eleve"),
    ], string="Niveau d'effort",
        config_parameter='releve_bancaire_ia.effort',
        default='medium',
        help="Plus l'effort est eleve, plus l'extraction est soignee et "
             "couteuse. « Moyen » suffit pour un releve lisible.")
