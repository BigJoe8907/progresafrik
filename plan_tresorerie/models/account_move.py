# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .tresorerie_config import GROUPE_RAF, a_le_role, est_valideur
from .tresorerie_rubrique import PRIORITES

# Champs que seuls la direction (ou son delegue) renseigne.
CHAMPS_DIRECTION = {'tresorerie_report_valide', 'tresorerie_priorite'}


class TresorerieReglementMixin(models.AbstractModel):
    """Date de reglement proposee, report et priorite d'une piece a payer
    (facture ou commande fournisseur). Le RAF propose ; la direction, ou son
    delegue, valide un report ou change une priorite."""
    _name = 'tresorerie.reglement.mixin'
    _description = "Reglement d'une piece dans le plan de tresorerie"

    # Champs de tresorerie du modele (le mixin et ceux que le modele ajoute).
    _champs_tresorerie = {'tresorerie_priorite', 'tresorerie_date_proposee',
                          'tresorerie_report_valide'}

    tresorerie_priorite = fields.Selection(
        PRIORITES, string="Priorite (tresorerie)", tracking=True,
        copy=False,
        help="Remplace, pour cette piece, la priorite portee par la fiche "
             "fournisseur. Reservee a la direction.")
    tresorerie_date_proposee = fields.Date(
        string="Date de reglement proposee", tracking=True, copy=False,
        help="Proposee par le RAF. Au-dela de l'echeance initiale, le report "
             "n'est pris en compte qu'apres validation par la direction.")
    tresorerie_report_valide = fields.Boolean(
        string="Report valide par la direction", tracking=True, copy=False)

    @api.model
    def _verifier_droits_tresorerie(self, champs, company=None):
        """Donnees de tresorerie : RAF et direction ; report et priorite :
        direction ou delegue."""
        if not champs or self.env.su:
            return
        companies = company or self.company_id
        if not a_le_role(self.env, GROUPE_RAF, companies):
            raise UserError(_(
                "Les donnees de tresorerie d'une piece sont reservees au RAF "
                "et a la direction."))
        if champs & CHAMPS_DIRECTION and not all(
                est_valideur(self.env, company=c)
                for c in companies or self.env.company):
            raise UserError(_(
                "Seule la direction (ou son delegue) valide un report ou "
                "change la priorite d'une piece."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            champs = {champ for champ in self._champs_tresorerie
                      if vals.get(champ)}
            if champs:
                self._verifier_droits_tresorerie(champs, self.env[
                    'res.company'].browse(vals.get('company_id')
                                          or self.env.company.id))
        return super().create(vals_list)

    def write(self, vals):
        champs = self._champs_tresorerie & set(vals)
        if champs and not self.env.su:
            # Retirer une validation de report n'est pas en valider une.
            if not vals.get('tresorerie_report_valide'):
                champs.discard('tresorerie_report_valide')
            self._verifier_droits_tresorerie(champs or {'tresorerie'})
            if 'tresorerie_date_proposee' in vals and \
                    'tresorerie_report_valide' not in vals:
                # Une nouvelle date proposee doit etre revalidee.
                vals['tresorerie_report_valide'] = False
        return super().write(vals)


class AccountMove(models.Model):
    _name = 'account.move'
    _inherit = ['account.move', 'tresorerie.reglement.mixin']

    _champs_tresorerie = TresorerieReglementMixin._champs_tresorerie | {
        'tresorerie_litige', 'tresorerie_litige_motif'}

    tresorerie_litige = fields.Boolean(
        string="En litige (hors prevision)", tracking=True, copy=False,
        help="Facture contestee : elle sort de la prevision active et "
             "apparait dans la liste des litiges du plan.")
    tresorerie_litige_motif = fields.Char(string="Motif du litige",
                                          tracking=True, copy=False)

    @api.constrains('tresorerie_litige', 'tresorerie_litige_motif')
    def _check_litige_motive(self):
        for move in self:
            if move.tresorerie_litige and not move.tresorerie_litige_motif:
                raise ValidationError(_(
                    "Un litige doit etre motive (%s).", move.display_name))


class PurchaseOrder(models.Model):
    _name = 'purchase.order'
    _inherit = ['purchase.order', 'tresorerie.reglement.mixin']
