# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

from .edi_constants import DECLARATION_TYPES


class EdiTemplate(models.Model):
    _name = 'edi.template'
    _description = "Modèle de fichier EDI (classeur DGI Bénin)"
    _order = 'declaration_type, id desc'

    name = fields.Char(string="Nom", required=True)
    declaration_type = fields.Selection(
        selection=DECLARATION_TYPES,
        string="Type d'annexe", required=True)
    template_file = fields.Binary(
        string="Fichier modèle (.xlsm)", required=True, attachment=True,
        help="Classeur Excel officiel de la DGI Bénin (edi-annexe-AIB, "
             "-TVA, -TVATE, -PRNR, -RIRF ou -DGI-CNSS), avec ses macros.")
    template_filename = fields.Char(string="Nom du fichier")
    company_id = fields.Many2one(
        'res.company', string="Société",
        default=lambda self: self.env.company)
    active = fields.Boolean(string="Actif", default=True)
    note = fields.Text(string="Remarques")

    @api.constrains('template_filename')
    def _check_extension(self):
        for rec in self:
            fname = (rec.template_filename or '').lower()
            if fname and not fname.endswith(('.xlsm', '.xlsx')):
                raise ValidationError(_(
                    "Le modèle doit être un classeur Excel (.xlsm de "
                    "préférence, pour conserver les macros de génération XML)."))

    @api.model
    def get_template_for(self, declaration_type, company):
        """Renvoie le modèle actif correspondant au type d'annexe."""
        template = self.search([
            ('declaration_type', '=', declaration_type),
            ('company_id', 'in', [company.id, False]),
        ], order='company_id desc, id desc', limit=1)
        return template
