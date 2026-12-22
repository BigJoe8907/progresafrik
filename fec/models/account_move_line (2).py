# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    fec_ecriture_let = fields.Char(
        string="Lettrage FEC",
        help="Code de lettrage (EcritureLet) tel qu'il figurait dans le FEC. "
             "N'est pas converti en lettrage Odoo natif au premier import ; "
             "sert uniquement à conserver l'information.",
        copy=False,
        index=True,
    )
    fec_date_let = fields.Date(
        string="Date de lettrage FEC",
        help="Date de lettrage (DateLet) issue du FEC d'origine.",
        copy=False,
    )
