# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    contrepartie_libre = fields.Boolean(
        string="Contrepartie libre sur les paiements",
        help="Affiche le compte de contrepartie sur les paiements de ce "
             "journal et autorise tout compte non bancaire (ex. 473110 pour "
             "un paiement tire pour le compte d'un mandant, 422 ou 431 pour "
             "un salaire ou une cotisation). Le standard se limite aux "
             "comptes fournisseurs et clients.")
