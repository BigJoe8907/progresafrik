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
from odoo import api, fields, models


class HrPayslip(models.Model):
    """Class for the inherited model hr_payslip. Computes the advance salary
       amount from approved salary advance requests."""
    _inherit = 'hr.payslip'

    avance_salaire = fields.Monetary(compute="_compute_avance_salaire", store=True, readonly=False)

    @api.depends('employee_id', 'date_from', 'date_to', 'payslip_run_id',
                 'payslip_run_id.is_13th_month', 'payslip_run_id.is_14th_month',
                 'payslip_run_id.is_15th_month')
    def _compute_avance_salaire(self):
        for slip in self:
            if not slip.employee_id or not slip.date_from or not slip.date_to:
                slip.avance_salaire = 0.0
                continue
            # Un bulletin de 13ème/14ème/15ème mois couvre la même période que
            # la paie normale : sans ce test, la même échéance était retenue sur
            # les deux bulletins et le salarié remboursait deux fois. La retenue
            # revient au bulletin ordinaire du mois — ou au bulletin de mois
            # supplémentaire quand il est le seul du mois.
            if hasattr(slip, '_bj_retenue_recurrente_due') and                     not slip._bj_retenue_recurrente_due():
                slip.avance_salaire = 0.0
                continue
            advances = self.env['salary.advance'].search([
                ('employee_id', '=', slip.employee_id.id),
                ('state', '=', 'approve'),
            ])
            total = 0.0
            for advance in advances:
                if advance.line_ids:
                    # Remboursement échelonné : seules les échéances tombant
                    # dans la période du bulletin sont retenues.
                    total += sum(advance.line_ids.filtered(
                        lambda line: slip.date_from <= line.date
                        <= slip.date_to).mapped('amount'))
                elif slip.date_from <= advance.date <= slip.date_to:
                    # Avances antérieures à l'échéancier : retenue intégrale
                    # sur le mois de la demande, comportement historique.
                    total += advance.advance
            slip.avance_salaire = total
