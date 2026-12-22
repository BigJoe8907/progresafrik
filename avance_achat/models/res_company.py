# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    avance_enabled = fields.Boolean(
        string="Activer les demandes d'achat direct", default=True,
        help="Si decoche, les controles du circuit ne s'appliquent pas a "
             "cette societe.")
    avance_picking_type_id = fields.Many2one(
        'stock.picking.type', string="Type de reception par defaut",
        domain="[('code', '=', 'incoming')]",
        help="Utilise pour generer la reception lorsque la demande ne "
             "precise pas d'entrepot.")
    avance_receipt_segregation = fields.Boolean(
        string="Receptionnaire different du demandeur", default=True,
        help="Si coche, la personne qui a etabli la demande ne peut pas "
             "constater elle-meme la reception des marchandises.")
