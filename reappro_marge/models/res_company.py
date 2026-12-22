# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    reappro_report_arbitrage = fields.Boolean(
        string="Joindre l'arbitrage de rentabilite au rapport", default=True,
        help="Ajoute au classeur une feuille Arbitrage : ce qu'on peut cesser "
             "de reapprovisionner et ce que cela libere, les marges a "
             "renegocier, les fiches a corriger, et le classement des "
             "ruptures par cout journalier.")
