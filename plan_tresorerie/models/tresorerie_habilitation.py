# -*- coding: utf-8 -*-
"""Roles de tresorerie distincts par societe.

Le groupe Odoo (lecture, RAF, direction) reste le niveau maximal d'un
utilisateur. Des qu'un role par societe lui est donne ici, il n'agit et ne
lit que dans les societes citees, au niveau indique (sans depasser son
groupe). Sans aucune ligne, son groupe vaut dans toutes ses societes."""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .tresorerie_config import niveau

# Fiches dont on peut etre abonne et qui portent des chiffres.
MODELES_SUIVIS = (
    'tresorerie.plan', 'tresorerie.ecart', 'tresorerie.saisie',
    'tresorerie.recurrent', 'tresorerie.achat.famille', 'tresorerie.config',
    'tresorerie.ligne.credit', 'tresorerie.delegation')

ROLES = [
    ('lecture', "Lecture seule"),
    ('raf', "Responsable administratif et financier"),
    ('direction', "Direction"),
]


class TresorerieHabilitation(models.Model):
    _name = 'tresorerie.habilitation'
    _description = "Role de tresorerie par societe"
    _inherit = ['mail.thread']
    _order = 'user_id, company_id'
    _rec_name = 'user_id'

    user_id = fields.Many2one(
        'res.users', string="Utilisateur", required=True, index=True,
        ondelete='cascade', tracking=True,
        domain="[('share', '=', False)]")
    company_id = fields.Many2one(
        'res.company', string="Societe", required=True, index=True,
        ondelete='cascade', tracking=True)
    role = fields.Selection(ROLES, string="Role", required=True,
                            default='lecture', tracking=True)

    _unique_societe = models.Constraint(
        'UNIQUE(user_id, company_id)',
        "Cet utilisateur a deja un role pour cette societe.")

    @api.constrains('user_id', 'company_id')
    def _check_societe(self):
        for ligne in self:
            if ligne.company_id not in ligne.user_id.sudo().company_ids:
                raise ValidationError(_(
                    "%(user)s n'a pas acces a la societe %(societe)s : "
                    "ouvrir d'abord cette societe sur sa fiche utilisateur.",
                    user=ligne.user_id.name, societe=ligne.company_id.name))

    def _vider_cache_regles(self):
        # Les regles d'acces lisent ces roles et sont mises en cache.
        self.env.registry.clear_cache()

    @api.model_create_multi
    def create(self, vals_list):
        lignes = super().create(vals_list)
        self._vider_cache_regles()
        lignes.user_id._desabonner_tresorerie()
        return lignes

    def write(self, vals):
        users = self.user_id
        resultat = super().write(vals)
        self._vider_cache_regles()
        (users | self.user_id)._desabonner_tresorerie()
        return resultat

    def unlink(self):
        users = self.user_id
        resultat = super().unlink()
        self._vider_cache_regles()
        users._desabonner_tresorerie()
        return resultat


class ResUsers(models.Model):
    _inherit = 'res.users'

    tresorerie_habilitation_ids = fields.One2many(
        'tresorerie.habilitation', 'user_id',
        string="Roles de tresorerie par societe")
    # Societes ou l'utilisateur a au moins ce niveau ; sans role par
    # societe, toutes ses societes (le groupe decide alors seul).
    tresorerie_lecture_company_ids = fields.Many2many(
        'res.company', compute='_compute_tresorerie_societes',
        compute_sudo=True, string="Tresorerie : lecture")
    tresorerie_raf_company_ids = fields.Many2many(
        'res.company', compute='_compute_tresorerie_societes',
        compute_sudo=True, string="Tresorerie : RAF")
    tresorerie_direction_company_ids = fields.Many2many(
        'res.company', compute='_compute_tresorerie_societes',
        compute_sudo=True, string="Tresorerie : direction")

    def _desabonner_tresorerie(self):
        """Un utilisateur sans role dans une societe ne suit plus ses fiches
        de tresorerie et n'y garde pas de tache : Odoo previent les abonnes
        sans verifier leurs droits."""
        for user in self:
            fermees = user.sudo().company_ids.filtered(
                lambda c: not niveau(self.env, user, c))
            if not fermees:
                continue
            for modele in MODELES_SUIVIS:
                fiches = self.env[modele].sudo().with_context(
                    active_test=False).search([
                        ('company_id', 'in', fermees.ids),
                        ('message_partner_ids', 'in', user.partner_id.ids)])
                fiches.message_unsubscribe(user.partner_id.ids)
                if 'activity_ids' in fiches._fields:
                    fiches.activity_ids.filtered(
                        lambda a: a.user_id == user).unlink()

    @api.depends('tresorerie_habilitation_ids.company_id',
                 'tresorerie_habilitation_ids.role', 'company_ids')
    def _compute_tresorerie_societes(self):
        for user in self:
            lignes = user.tresorerie_habilitation_ids
            if not lignes:
                user.tresorerie_lecture_company_ids = user.company_ids
                user.tresorerie_raf_company_ids = user.company_ids
                user.tresorerie_direction_company_ids = user.company_ids
                continue
            user.tresorerie_lecture_company_ids = lignes.company_id
            user.tresorerie_raf_company_ids = lignes.filtered(
                lambda l: l.role in ('raf', 'direction')).company_id
            user.tresorerie_direction_company_ids = lignes.filtered(
                lambda l: l.role == 'direction').company_id
