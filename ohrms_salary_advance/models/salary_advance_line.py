# -*- coding: utf-8 -*-
#############################################################################
#    A part of Open HRMS Project <https://www.openhrms.com>
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2025-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Techno Solutions(<https://www.cybrosys.com>)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
#############################################################################
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class SalaryAdvanceLine(models.Model):
    """Échéance de remboursement d'une avance sur salaire. Chaque ligne est
       retenue sur le bulletin dont la période contient sa date."""
    _name = "salary.advance.line"
    _description = "Échéance d'Avance sur Salaire"
    _order = "date, id"

    advance_id = fields.Many2one('salary.advance', string="Avance",
                                 required=True, ondelete='cascade',
                                 index=True,
                                 help="Avance sur salaire remboursée par cette "
                                      "échéance.")
    date = fields.Date(string="Échéance", required=True,
                       help="Mois de retenue : la ligne est déduite du "
                            "bulletin dont la période contient cette date.")
    amount = fields.Monetary(string="Montant", required=True,
                             help="Montant retenu sur le bulletin de ce mois.")
    currency_id = fields.Many2one('res.currency', string="Devise",
                                  related='advance_id.currency_id',
                                  readonly=True,
                                  help="Devise de l'avance.")
    employee_id = fields.Many2one('hr.employee', string="Employé",
                                  related='advance_id.employee_id',
                                  store=True, readonly=True,
                                  help="Employé concerné par l'échéance.")
    company_id = fields.Many2one('res.company', string="Société",
                                 related='advance_id.company_id',
                                 store=True, readonly=True,
                                 help="Société de l'avance.")
    state = fields.Selection(related='advance_id.state', string="Statut",
                             readonly=True,
                             help="Statut de l'avance à laquelle appartient "
                                  "l'échéance.")

    @api.constrains('amount')
    def _check_amount(self):
        """Une échéance ne peut pas être nulle ou négative."""
        for line in self:
            if line.amount <= 0.0:
                raise ValidationError(
                    _("Le montant d'une échéance doit être strictement "
                      "positif."))

    # ------------------------------------------------------------------
    # Report sur les bulletins en brouillon
    # ------------------------------------------------------------------
    # C'est l'échéance qui désigne le mois de la retenue : déplacer sa date
    # ou changer son montant change le bulletin qui la supporte. Le report
    # passe par l'avance, qui sait n'écrire que sur les bulletins en
    # brouillon et ne jamais bloquer l'appelant.
    def _bj_employes_concernes(self):
        """Salariés dont un bulletin peut dépendre de ces échéances.

        Seule une avance approuvée entre dans un bulletin : voir
        `salary.advance._bj_employes_concernes`.
        """
        return self.filtered(
            lambda ligne: ligne.advance_id.state == 'approve').employee_id

    def _bj_reporter(self, employees):
        self.env['salary.advance']._bj_reporter_sur_bulletins(employees)

    @api.model_create_multi
    def create(self, vals_list):
        lignes = super().create(vals_list)
        lignes._bj_reporter(lignes._bj_employes_concernes())
        return lignes

    def write(self, vals):
        concernes = self._bj_employes_concernes()
        res = super().write(vals)
        if {'date', 'amount', 'advance_id'} & set(vals):
            self._bj_reporter(concernes | self._bj_employes_concernes())
        return res

    def unlink(self):
        # Relevés avant la suppression : après, la ligne n'existe plus.
        concernes = self._bj_employes_concernes()
        res = super().unlink()
        self.browse()._bj_reporter(concernes)
        return res
