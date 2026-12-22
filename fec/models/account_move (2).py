# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    fec_ecriture_num = fields.Char(
        string="N° Écriture FEC d'origine",
        help="Numéro d'écriture (EcritureNum) tel qu'il figurait dans le "
             "fichier FEC importé. Permet la traçabilité avec le système source.",
        copy=False,
        index=True,
    )
    fec_piece_ref = fields.Char(
        string="Référence pièce FEC",
        help="Référence de la pièce (PieceRef) issue du FEC d'origine.",
        copy=False,
    )
    fec_import_id = fields.Many2one(
        comodel_name='fec.import.log',
        string="Import FEC d'origine",
        help="Trace de l'import FEC ayant créé cette écriture. "
             "Permet de lister/annuler en masse.",
        ondelete='set null',
        copy=False,
        index=True,
    )
