from odoo import models, fields, api
from odoo.exceptions import ValidationError


class RapportCAWizard(models.TransientModel):
    _name = 'rapport.ca.wizard'
    _description = 'Wizard pour le Rapport CA par Caissier'

    filter_type = fields.Selection([
        ('date_order', 'Date de commande'),
        ('normalization_date', 'Date de normalisation'),
    ], string='Filtrer par', required=True, default='date_order',
        help="Date de commande : commandes dont la date de commande est dans la période.\n"
             "Date de normalisation : commandes normalisées (e-MECeF) dans la période, "
             "quelle que soit leur date de commande.")
    date_start = fields.Datetime(string='Date de début', required=True, default=fields.Datetime.now)
    date_end = fields.Datetime(string='Date de fin', required=True, default=fields.Datetime.now)

    def action_generate_report(self):
        self.ensure_one()
        if self.date_start > self.date_end:
            raise ValidationError('La date de début doit être antérieure à la date de fin.')

        data = {
            'form_data': self.read()[0],
        }
        return self.env.ref('rapport_ca.action_report_rapport_ca').report_action(self, data=data)
