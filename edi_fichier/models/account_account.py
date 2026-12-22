# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountAccount(models.Model):
    _inherit = 'account.account'

    edi_withholding_applicable = fields.Boolean(
        string="Appliquer une retenue à la source",
        default=False,
        help="À cocher sur les comptes de prestations de services : "
             "charges (honoraires, sous-traitance, loyers...) pour les "
             "retenues que vous opérez, produits pour les retenues que "
             "vos clients opèrent sur vos factures. Dès "
             "qu'une ligne de facture utilise ce compte, le "
             "champ « Taxe retenue » de la facture devient obligatoire et "
             "la retenue (AIB, TVATE, PRNR, RIRF) est calculée uniquement "
             "sur les lignes imputées à des comptes cochés : sur une "
             "facture mêlant marchandises et prestation, seule la "
             "prestation est retenue.")
