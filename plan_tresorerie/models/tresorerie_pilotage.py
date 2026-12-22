# -*- coding: utf-8 -*-
"""Reglages de pilotage : seuils par periode, regles de priorite,
delegations de validation."""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .tresorerie_config import GROUPE_DIRECTION, GROUPE_RAF, a_le_role
from .tresorerie_rubrique import PRIORITES


class TresorerieSeuilPeriode(models.Model):
    """Seuil d'alerte propre a une periode (avant les paies, fin d'annee)."""
    _name = 'tresorerie.seuil.periode'
    _description = "Seuil d'alerte par periode"
    _inherit = ['tresorerie.societe.mixin']
    _order = 'date_debut, id'

    config_id = fields.Many2one('tresorerie.config', string="Parametres",
                                required=True, ondelete='cascade',
                                index=True)
    company_id = fields.Many2one(related='config_id.company_id', store=True)
    currency_id = fields.Many2one(related='config_id.currency_id')
    name = fields.Char(string="Motif", required=True)
    date_debut = fields.Date(string="Du", required=True)
    date_fin = fields.Date(string="Au", required=True)
    montant = fields.Monetary(string="Seuil", required=True)

    @api.constrains('date_debut', 'date_fin', 'montant')
    def _check_periode(self):
        for periode in self:
            if periode.date_fin < periode.date_debut:
                raise ValidationError(_(
                    "La periode « %s » se termine avant de commencer.",
                    periode.name))
            if periode.montant < 0:
                raise ValidationError(_("Un seuil ne peut pas etre negatif."))


class TresorerieReglePriorite(models.Model):
    """Priorite attribuee par regle, quand ni la facture ni la fiche du
    fournisseur n'en portent une. Toutes les conditions renseignees doivent
    etre remplies ; la premiere regle qui convient l'emporte."""
    _name = 'tresorerie.regle.priorite'
    _description = "Regle de priorite de reglement"
    _inherit = ['tresorerie.societe.mixin']
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    name = fields.Char(string="Regle", required=True)
    company_id = fields.Many2one('res.company', string="Societe",
                                 required=True, index=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    priorite = fields.Selection(PRIORITES, string="Priorite", required=True)
    categorie_ids = fields.Many2many(
        'res.partner.category', string="Etiquettes du fournisseur",
        help="Le fournisseur porte au moins une de ces etiquettes.")
    prefixes = fields.Char(
        string="Comptes de charge",
        help="Prefixes de comptes separes par des virgules (ex. 605,6052) : "
             "une ligne de la facture au moins est passee sur l'un d'eux.")
    montant_min = fields.Monetary(
        string="A partir de",
        help="Reste a payer egal ou superieur a ce montant.")

    @api.constrains('name', 'priorite', 'categorie_ids', 'prefixes',
                    'montant_min')
    def _check_conditions(self):
        for regle in self:
            if not (regle.categorie_ids or (regle.prefixes or '').strip()
                    or regle.montant_min):
                raise ValidationError(_(
                    "La regle « %s » n'a aucune condition : elle "
                    "s'appliquerait a tout. Utilisez plutot la priorite par "
                    "defaut des rubriques.", regle.name))

    def _liste_prefixes(self):
        self.ensure_one()
        return [p.strip() for p in (self.prefixes or '').split(',')
                if p.strip()]

    def _convient(self, partner, codes, montant):
        """``codes`` : codes des comptes de charge de la piece (peut etre
        vide pour une commande)."""
        self.ensure_one()
        if self.categorie_ids and not (self.categorie_ids
                                       & partner.category_id):
            return False
        prefixes = self._liste_prefixes()
        if prefixes and not any(code.startswith(prefixe)
                                for code in codes for prefixe in prefixes):
            return False
        if self.montant_min and montant < self.montant_min:
            return False
        return True


class TresorerieDelegation(models.Model):
    """Un membre de la direction confie ses validations a un autre
    utilisateur pendant une periode (conges, deplacement). Le delegue ne
    valide jamais ce qu'il a lui-meme prepare."""
    _name = 'tresorerie.delegation'
    _description = "Delegation de validation de tresorerie"
    _inherit = ['tresorerie.societe.mixin', 'mail.thread']
    _order = 'date_debut desc, id desc'

    delegant_id = fields.Many2one(
        'res.users', string="Membre de la direction", required=True,
        default=lambda self: self.env.user, tracking=True)
    delegataire_id = fields.Many2one(
        'res.users', string="Delegue", required=True, tracking=True)
    company_id = fields.Many2one('res.company', string="Societe",
                                 required=True, index=True,
                                 default=lambda self: self.env.company)
    date_debut = fields.Date(string="Du", required=True, tracking=True,
                             default=fields.Date.context_today)
    date_fin = fields.Date(string="Au", required=True, tracking=True)
    motif = fields.Char(string="Motif", tracking=True)
    en_vigueur = fields.Boolean(string="En vigueur",
                                compute='_compute_en_vigueur')

    @api.depends('date_debut', 'date_fin')
    def _compute_en_vigueur(self):
        jour = fields.Date.context_today(self)
        for delegation in self:
            # Dates encore vides sur une delegation en cours de saisie.
            delegation.en_vigueur = bool(
                delegation.date_debut and delegation.date_fin
                and delegation.date_debut <= jour <= delegation.date_fin)

    @api.constrains('delegant_id', 'delegataire_id', 'date_debut',
                    'date_fin', 'company_id')
    def _check_delegation(self):
        for delegation in self:
            if delegation.date_fin < delegation.date_debut:
                raise ValidationError(_(
                    "La delegation se termine avant de commencer."))
            if delegation.delegataire_id == delegation.delegant_id:
                raise ValidationError(_(
                    "On ne se delegue pas a soi-meme."))
            if not a_le_role(self.env, GROUPE_DIRECTION,
                             delegation.company_id, delegation.delegant_id):
                raise ValidationError(_(
                    "%s n'est pas membre de la direction de cette societe : "
                    "il n'a pas de validation a deleguer.", delegation.delegant_id.name))
            if not a_le_role(self.env, GROUPE_RAF, delegation.company_id,
                             delegation.delegataire_id):
                raise ValidationError(_(
                    "%s doit avoir au moins le role RAF du plan de "
                    "tresorerie de cette societe pour recevoir une "
                    "delegation.",
                    delegation.delegataire_id.name))
