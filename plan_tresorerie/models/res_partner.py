# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .tresorerie_config import GROUPE_RAF, a_le_role
from .tresorerie_rubrique import PRIORITES

CHAMPS_TRESORERIE = ('tresorerie_priorite', 'tresorerie_rubrique_id')


class ResPartner(models.Model):
    _inherit = 'res.partner'

    tresorerie_priorite = fields.Selection(
        PRIORITES, string="Priorite de reglement", company_dependent=True,
        tracking=True,
        help="Priorite par defaut des reglements a ce fournisseur dans le "
             "plan de tresorerie. La direction peut la modifier facture par "
             "facture.")
    tresorerie_rubrique_id = fields.Many2one(
        'tresorerie.rubrique', string="Rubrique de tresorerie",
        company_dependent=True,
        domain="[('sens', 'in', ('sortie', 'les_deux'))]",
        help="Rubrique des factures de ce fournisseur dans le plan (ex. "
             "loyer, energie, intragroupe). Vide : « Fournisseurs - "
             "factures ».")

    def _verifier_droits_tresorerie(self, vals, creation=False):
        if self.env.su or a_le_role(self.env, GROUPE_RAF):
            return
        for champ in CHAMPS_TRESORERIE:
            if champ not in vals:
                continue
            nouveau = vals[champ] or False
            if creation:
                change = bool(nouveau)
            else:
                change = any(
                    ((p[champ].id if champ.endswith('_id') else p[champ])
                     or False) != nouveau for p in self)
            if change:
                raise UserError(_(
                    "La priorite et la rubrique de tresorerie d'un "
                    "fournisseur sont reservees au RAF et a la direction."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._verifier_droits_tresorerie(vals, creation=True)
        return super().create(vals_list)

    def write(self, vals):
        self._verifier_droits_tresorerie(vals)
        return super().write(vals)
