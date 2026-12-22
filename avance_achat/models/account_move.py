# -*- coding: utf-8 -*-
from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    avance_id = fields.Many2one(
        'avance.achat', string="Demande d'achat direct",
        ondelete='set null', index=True, copy=False,
        help="Demande a l'origine de cette facture. Plusieurs factures "
             "peuvent etre rattachees a la meme demande.")


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    avance_line_id = fields.Many2one(
        'avance.achat.line', string="Ligne de demande",
        ondelete='set null', index=True, copy=False,
        help="Sert a calculer la quantite deja facturee sur la demande.")


class AccountPartialReconcile(models.Model):
    _inherit = 'account.partial.reconcile'

    @api.model_create_multi
    def create(self, vals_list):
        """Le lettrage est le moment ou une facture devient reellement payee.
        On y accroche la cloture automatique de la demande, plutot qu'a un
        champ calcule dont l'ecriture ne passe pas toujours par `write`."""
        partials = super().create(vals_list)
        moves = (partials.debit_move_id.move_id
                 | partials.credit_move_id.move_id)
        avances = moves.mapped('avance_id')
        if avances:
            avances._try_auto_close()
        return partials
