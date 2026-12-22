# models/pos_order.py
from odoo import models, fields, api

class PosOrder(models.Model):
    _inherit = 'pos.order'

    x_reference_from_note = fields.Char(
        string="Référence (depuis note POS)",
        compute='_compute_reference_from_note',
        store=True,           # Important : stocké en base
        readonly=True
    )

    @api.depends('general_customer_note')
    def _compute_reference_from_note(self):
        for order in self:
            note = (order.general_customer_note or "").strip()
            # On garde toute la note (ou juste la première ligne si tu veux)
            order.x_reference_from_note = note if note else False

    # ON FORCE LA MISE À JOUR À LA CRÉATION DE LA COMMANDE
    @api.model
    def create(self, vals):
        order = super(PosOrder, self).create(vals)
        # Si la note est déjà là dans les vals (cas POS), on met à jour le champ
        if order.general_customer_note:
            order._compute_reference_from_note()
        return order