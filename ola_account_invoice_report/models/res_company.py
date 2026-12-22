# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    ola_invoice_legal_note = fields.Text(
        string="Mentions légales du bas de facture",
        help="Imprimées en petits caractères sous les totaux, avant le bloc "
             "e-MECeF. Propres à chaque société : le gabarit d'impression est "
             "commun, ces mentions ne le sont pas. Laissé vide, rien ne "
             "s'imprime.")
