# -*- coding: utf-8 -*-
"""Le compte bancaire d'un salarié est « fiable » dès sa création.

Odoo refuse de payer un salaire sur un compte qui n'autorise pas l'envoi
d'argent (`allow_out_payment`). La case protège contre un RIB de fournisseur
substitué par fraude ; pour un salarié, le compte est saisi par la RH à partir
de ses propres pièces : la cocher à chaque fois n'apportait qu'un oubli
possible, découvert le jour du virement.

Seuls les comptes dont le titulaire est le contact d'un salarié sont concernés.
Un compte de fournisseur ou de client garde le comportement d'Odoo : non
fiable tant que quelqu'un ne l'a pas vérifié. Une valeur explicitement fournie
à la création est toujours respectée.
"""
from odoo import api, models


class ResPartnerBank(models.Model):
    _inherit = 'res.partner.bank'

    @api.model_create_multi
    def create(self, vals_list):
        partenaires = {v['partner_id'] for v in vals_list
                       if v.get('partner_id') and 'allow_out_payment' not in v}
        if partenaires:
            salaries = set(self.env['hr.employee'].sudo().with_context(active_test=False).search(
                [('work_contact_id', 'in', list(partenaires))]).work_contact_id.ids)
            for vals in vals_list:
                if 'allow_out_payment' not in vals and vals.get('partner_id') in salaries:
                    vals['allow_out_payment'] = True
        return super().create(vals_list)
