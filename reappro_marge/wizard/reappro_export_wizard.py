# -*- coding: utf-8 -*-
"""Export a la demande : le detail par magasin filtre, plus la marge des
memes articles, dans un seul classeur."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

# Chaque filtre est a cases a cocher : aucune case cochee = pas de filtre sur
# ce critere, plusieurs cases cochees = n'importe laquelle d'entre elles
# (ex. Urgent + Prioritaire, ou Classe A + Classe B).
URGENCY_OPTIONS = [
    ('urgency_critical', 'critical'),
    ('urgency_high', 'high'),
    ('urgency_medium', 'medium'),
    ('urgency_none', 'none'),
]
ABC_OPTIONS = [
    ('abc_a', 'a'),
    ('abc_b', 'b'),
    ('abc_c', 'c'),
]
PROFILE_OPTIONS = [
    ('profile_regular', 'regular'),
    ('profile_erratic', 'erratic'),
    ('profile_intermittent', 'intermittent'),
    ('profile_lumpy', 'lumpy'),
    ('profile_none', 'none'),
]


class ReapproExportWizard(models.TransientModel):
    _name = 'reappro.export.wizard'
    _description = "Exporter le rapport de reapprovisionnement et de marge"

    company_id = fields.Many2one(
        'res.company', string="Societe", required=True,
        default=lambda self: self.env.company)
    warehouse_ids = fields.Many2many(
        'stock.warehouse', string="Entrepots",
        help="Laisser vide pour exporter tous les entrepots de la societe.")
    categ_ids = fields.Many2many(
        'product.category', string="Categories",
        help="Laisser vide pour toutes les categories. Une categorie "
             "selectionnee inclut ses sous-categories.")

    # ------------------------------------------------------------------
    # Urgence
    # ------------------------------------------------------------------
    urgency_critical = fields.Boolean(string="Urgent")
    urgency_high = fields.Boolean(string="Prioritaire")
    urgency_medium = fields.Boolean(string="A surveiller")
    urgency_none = fields.Boolean(string="Sans urgence")

    # ------------------------------------------------------------------
    # Classe ABC
    # ------------------------------------------------------------------
    abc_a = fields.Boolean(string="A")
    abc_b = fields.Boolean(string="B")
    abc_c = fields.Boolean(string="C")

    # ------------------------------------------------------------------
    # Profil de demande
    # ------------------------------------------------------------------
    profile_regular = fields.Boolean(string="Reguliere")
    profile_erratic = fields.Boolean(string="Erratique")
    profile_intermittent = fields.Boolean(string="Intermittente")
    profile_lumpy = fields.Boolean(string="Sporadique")
    profile_none = fields.Boolean(string="Aucun mouvement")

    @api.onchange('company_id')
    def _onchange_company_id(self):
        if not self.company_id:
            return
        self.warehouse_ids = self.env['stock.warehouse'].search(
            [('company_id', '=', self.company_id.id),
             ('id', 'in', self.warehouse_ids.ids)])

    def _checked_values(self, options):
        """Valeurs dont la case a cocher correspondante est cochee."""
        return [value for field_name, value in options if self[field_name]]

    def _domain(self):
        self.ensure_one()
        domain = [('company_id', '=', self.company_id.id),
                  ('excluded', '=', False)]
        if self.warehouse_ids:
            domain.append(('warehouse_id', 'in', self.warehouse_ids.ids))
        urgencies = self._checked_values(URGENCY_OPTIONS)
        if urgencies:
            domain.append(('urgency', 'in', urgencies))
        abc_classes = self._checked_values(ABC_OPTIONS)
        if abc_classes:
            domain.append(('abc_class', 'in', abc_classes))
        profiles = self._checked_values(PROFILE_OPTIONS)
        if profiles:
            domain.append(('demand_profile', 'in', profiles))
        if self.categ_ids:
            categ_ids = self.env['product.category'].search(
                [('id', 'child_of', self.categ_ids.ids)]).ids
            domain.append(('categ_id', 'in', categ_ids))
        return domain

    def action_export(self):
        self.ensure_one()
        attachment = self.env['reappro.analysis'].build_export_attachment(self)
        if not attachment:
            raise UserError(_(
                "Aucune ligne ne correspond a ces filtres. Verifiez qu'une "
                "analyse a ete calculee pour cette societe (menu Calculer "
                "l'analyse), ou elargissez les filtres."))
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'self',
        }
