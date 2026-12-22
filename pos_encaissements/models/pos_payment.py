# -*- coding: utf-8 -*-
from odoo import fields, models


class PosPayment(models.Model):
    _inherit = 'pos.payment'

    # Ces trois champs existent deja en base, mais a travers des relations que
    # l'on ne peut pas utiliser pour regrouper. Les stocker est la seule facon
    # d'obtenir un etat croise par caisse ou par journal.
    config_id = fields.Many2one(
        related='session_id.config_id', string="Caisse",
        store=True, index=True, readonly=True,
        help="Point de vente auquel la session du paiement est rattachee.")
    journal_id = fields.Many2one(
        related='payment_method_id.journal_id', string="Journal",
        store=True, index=True, readonly=True,
        help="Journal comptable alimente par ce mode de paiement. C'est le lien "
             "avec le releve bancaire ou le brouillard de caisse.")
    is_cash_count = fields.Boolean(
        related='payment_method_id.is_cash_count', string="Especes",
        store=True, readonly=True,
        help="Vrai pour les modes de paiement comptes en especes a la fermeture "
             "de la caisse.")
