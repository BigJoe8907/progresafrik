# -*- coding: utf-8 -*-
from odoo import fields, models


class EdiDeclarationLine(models.Model):
    _inherit = 'edi.declaration.line'

    employee_id = fields.Many2one(
        'hr.employee', string="Salarié", ondelete='set null')
    payslip_id = fields.Many2one(
        'hr.payslip', string="Fiche de paie", ondelete='set null',
        help="Première fiche de paie de la période prise en compte pour "
             "ce salarié (les montants cumulent toutes les fiches "
             "validées de la période).")
