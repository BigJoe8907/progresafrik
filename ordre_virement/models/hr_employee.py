# -*- coding: utf-8 -*-
"""Les coordonnées bancaires du salarié viennent d'Odoo, pas d'ici.

Ce module portait ses propres `bank_id` et `account_number` sur la fiche
employé. Odoo en a déjà : `bank_account_id` pointe sur un `res.partner.bank`
qui contient le numéro de compte — l'IBAN ou le RIB s'y saisit tel quel — et
la banque, laquelle porte son code. Les écrans, les rapports et le lettrage
bancaire savent tous le lire.

Garder les deux revenait à saisir un RIB à deux endroits et à laisser
quelqu'un découvrir, un jour de virement, que les deux ne disaient pas la
même chose.
"""
from odoo import models


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    def _ov_compte_bancaire(self):
        """Le compte à créditer pour ce salarié.

        Odoo 18 porte un seul compte sur la fiche (`bank_account_id`). Les
        noms des versions suivantes — compte principal, liste de comptes —
        restent lus s'ils existent. Renvoie un enregistrement vide si le
        salarié n'a pas de compte, à charge pour l'appelant de le signaler.
        """
        self.ensure_one()
        for champ in ('bank_account_id', 'primary_bank_account_id', 'bank_account_ids'):
            if champ in self._fields and self[champ]:
                return self[champ][:1]
        return self.env['res.partner.bank']
