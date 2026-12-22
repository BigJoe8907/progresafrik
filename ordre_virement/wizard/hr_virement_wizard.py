# -*- coding: utf-8 -*-
from odoo import models, fields, api

class HrVirementWizard(models.TransientModel):
    _name = 'hr.virement.wizard'
    _description = 'Wizard de génération d\'ordre de virement'

    payslip_run_id = fields.Many2one(
        'hr.payslip.run', 
        string='Lot de paie', 
        required=True,
    )
    source_bank_id = fields.Many2one(
        'res.bank', 
        string='Banque Source', 
        required=True
    )

    def action_generate(self):
        """
        Appelle la méthode de génération sur le lot de paie avec la banque sélectionnée.
        """
        self.ensure_one()
        return self.payslip_run_id.with_context(source_bank_id=self.source_bank_id.id).action_generate_virement()
