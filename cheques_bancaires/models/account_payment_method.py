# -*- coding: utf-8 -*-
from odoo import api, models


class AccountPaymentMethod(models.Model):
    _inherit = 'account.payment.method'

    @api.model
    def _get_payment_method_information(self):
        """Declare la methode entrante « Cheque recu ».

        Le standard ne connait le cheque que dans le sens sortant
        (`check_printing`, pour l'impression). Sans cette declaration, la
        methode existe mais aucun journal ne peut la proposer.
        """
        res = super()._get_payment_method_information()
        res['cheque_recu'] = {'mode': 'multi', 'type': ('bank',)}
        return res
