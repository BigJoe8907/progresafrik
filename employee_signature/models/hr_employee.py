from odoo import models, fields

class Employee(models.Model):
    _inherit = 'hr.employee'
    signature = fields.Binary(string="Signature", attachment=True)

    def clear_signature(self):
        for employee in self:
            employee.signature = False
