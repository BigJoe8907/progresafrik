# -*- coding: utf-8 -*-
from odoo import api, fields, models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    avance_id = fields.Many2one(
        'avance.achat', string="Demande d'achat direct",
        ondelete='set null', index=True, copy=False, readonly=True)

    def button_validate(self):
        """La validation de la reception vaut constat : la demande passe
        d'elle-meme en « Receptionnee ». Il n'y a plus de geste separe."""
        for picking in self.filtered('avance_id'):
            picking.avance_id._check_receipt_segregation()
        res = super().button_validate()
        # `button_validate` peut renvoyer un assistant (backorder, lots) sans
        # avoir termine : on ne se fie qu'a l'etat reel du transfert.
        for picking in self.filtered(
                lambda p: p.avance_id and p.state == 'done'):
            picking.avance_id._register_receipt(picking)
        return res


class StockMove(models.Model):
    _inherit = 'stock.move'

    avance_line_id = fields.Many2one(
        'avance.achat.line', string="Ligne de demande",
        ondelete='set null', index=True, copy=False, readonly=True)

    @api.model
    def _prepare_merge_moves_distinct_fields(self):
        """Deux lignes de demande portant le meme article restent deux
        mouvements : la fusion automatique d'Odoo perdrait le lien de l'une
        d'elles, et la colonne « Recu » de la demande avec."""
        return super()._prepare_merge_moves_distinct_fields() + [
            'avance_line_id']
