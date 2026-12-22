# -*- coding: utf-8 -*-
from odoo import api, fields, models, _

from odoo.addons.edi_fichier.models.edi_constants import MONTHS


class EdiExportWizard(models.TransientModel):
    _name = 'edi.export.wizard'
    _description = "Assistant de génération de fichier EDI"

    @api.model
    def _selection_declaration_type(self):
        """Seules les annexes « activées » par le paramétrage sont
        proposées : une annexe apparaît dès qu'une taxe active de la
        société courante porte sa catégorie EDI ; la DGI-CNSS apparaît
        si le module pont paie est installé."""
        return self.env['edi.declaration']._available_declaration_types(
            self.env.company)

    @api.model
    def _default_declaration_type(self):
        available = self._selection_declaration_type()
        keys = [k for k, _label in available]
        return 'tva' if 'tva' in keys else (keys[0] if keys else False)

    declaration_type = fields.Selection(
        selection='_selection_declaration_type',
        string="Type d'annexe", required=True,
        default=_default_declaration_type,
        help="La liste ne contient que les annexes pour lesquelles au "
             "moins une taxe de la société porte la catégorie EDI "
             "correspondante (onglet Fichier EDI de la taxe). Pour "
             "activer une annexe, catégorisez une taxe ; pour la "
             "retirer, archivez ou décatégorisez ses taxes.")
    period_month = fields.Selection(
        selection=MONTHS, string="Mois", required=True,
        default=lambda self: str(fields.Date.context_today(self).month))
    period_year = fields.Integer(
        string="Année", required=True,
        default=lambda self: fields.Date.context_today(self).year)
    company_id = fields.Many2one(
        'res.company', string="Société", required=True,
        default=lambda self: self.env.company)

    def action_generate(self):
        """Crée la déclaration et collecte les lignes (factures de la
        période, ou fiches de paie pour la DGI-CNSS).

        Les natures EDI, le prorata et les taux de retenue viennent
        directement des taxes (onglet « Fichier EDI » de chaque taxe)
        — il n'y a plus rien à choisir ici.
        """
        self.ensure_one()
        declaration = self.env['edi.declaration'].create({
            'declaration_type': self.declaration_type,
            'period_month': self.period_month,
            'period_year': self.period_year,
            'company_id': self.company_id.id,
        })
        declaration.action_collect_lines()
        return {
            'name': _("Déclaration EDI"),
            'type': 'ir.actions.act_window',
            'res_model': 'edi.declaration',
            'res_id': declaration.id,
            'view_mode': 'form',
            'target': 'current',
        }
