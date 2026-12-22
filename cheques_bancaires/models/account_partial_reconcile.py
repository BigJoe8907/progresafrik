# -*- coding: utf-8 -*-
"""Etat du cheque suivi sur tout lettrage, quel que soit l'ecran.

Le bouton « Rapprocher » du module passe le cheque a « Encaisse », mais le
comptable peut aussi rapprocher la ligne de releve dans l'ecran standard,
ou delettrer apres coup. Tout lettrage cree ou supprime un
`account.partial.reconcile` : c'est ici que l'etat du cheque se recale.
"""
from odoo import api, models


class AccountPartialReconcile(models.Model):
    _inherit = 'account.partial.reconcile'

    @api.model_create_multi
    def create(self, vals_list):
        partials = super().create(vals_list)
        (partials.debit_move_id | partials.credit_move_id) \
            .payment_id._synchroniser_cheque_releve()
        return partials

    def unlink(self):
        paiements = (self.debit_move_id | self.credit_move_id).payment_id
        res = super().unlink()
        paiements.exists()._synchroniser_cheque_releve()
        return res
