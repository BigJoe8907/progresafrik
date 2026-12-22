# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .tresorerie_config import (
    GROUPE_DIRECTION, a_le_role, est_valideur, valideurs)
from .tresorerie_rubrique import PRIORITES

ETATS = [
    ('brouillon', "Brouillon"),
    ('soumise', "A valider"),
    ('validee', "Validee"),
    ('rapprochee', "Rapprochee"),
    ('refusee', "Refusee"),
    ('annulee', "Annulee"),
]

# Champs que l'on peut encore renseigner une fois la saisie soumise.
CHAMPS_LIBRES = {'piece_id', 'commande_id', 'note', 'message_main_attachment_id',
                 'activity_ids', 'message_follower_ids', 'message_ids'}
# Champs qui ne changent que par les boutons du cycle de vie.
CHAMPS_CYCLE = {'state', 'auteur_id', 'valide_par_id', 'valide_le',
                'motif_refus', 'premiere_validation_par_id',
                'premiere_validation_le'}


class TresorerieSaisie(models.Model):
    """Flux exceptionnel saisi a la main (formation, voyage, investissement,
    financement verse...).

    Il n'entre dans le plan qu'une fois valide par la direction, jamais par
    son auteur. Il en sort des qu'il est rapproche de sa piece definitive,
    qui prend alors le relais (facture, paiement). Toute modification est
    journalisee dans le fil de discussion.
    """
    _name = 'tresorerie.saisie'
    _description = "Saisie exceptionnelle du plan de tresorerie"
    _inherit = ['tresorerie.societe.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string="Libelle", required=True, tracking=True)
    state = fields.Selection(ETATS, string="Etat", default='brouillon',
                             required=True, tracking=True, copy=False,
                             index=True)
    company_id = fields.Many2one(
        'res.company', string="Societe", required=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    auteur_id = fields.Many2one(
        'res.users', string="Auteur", required=True, readonly=True,
        default=lambda self: self.env.user, copy=False)
    nature = fields.Selection(
        [('formation', "Formation"), ('voyage', "Voyage"),
         ('investissement', "Investissement"),
         ('financement', "Apport ou emprunt verse"),
         ('remboursement', "Remboursement d'emprunt"),
         ('autre', "Autre")],
        string="Nature", required=True, default='autre', tracking=True)
    sens = fields.Selection(
        [('entree', "Encaissement"), ('sortie', "Decaissement")],
        string="Sens", required=True, default='sortie', tracking=True)
    montant = fields.Monetary(string="Montant", required=True,
                              tracking=True)
    date = fields.Date(string="Date prevue", required=True, tracking=True)
    rubrique_id = fields.Many2one(
        'tresorerie.rubrique', string="Rubrique", required=True,
        tracking=True,
        domain="[('sens', 'in', (sens, 'les_deux')), "
               "('company_id', 'in', (False, company_id))]")
    priorite = fields.Selection(PRIORITES, string="Priorite", tracking=True)
    compte_id = fields.Many2one('tresorerie.compte', string="Compte",
                                tracking=True, check_company=True)
    partner_id = fields.Many2one('res.partner', string="Tiers",
                                 tracking=True, check_company=True)
    justificatif_ids = fields.Many2many(
        'ir.attachment', 'tresorerie_saisie_attachment_rel', 'saisie_id',
        'attachment_id', string="Justificatifs", copy=False)
    note = fields.Text(string="Commentaire")
    valide_par_id = fields.Many2one('res.users', string="Validee par",
                                    readonly=True, copy=False, tracking=True)
    valide_le = fields.Datetime(string="Validee le", readonly=True,
                                copy=False)
    motif_refus = fields.Text(string="Motif du refus", readonly=True,
                              copy=False, tracking=True)
    premiere_validation_par_id = fields.Many2one(
        'res.users', string="Premiere validation par", readonly=True,
        copy=False, tracking=True,
        help="Au-dela du palier de double validation, une seconde "
             "validation par un autre membre de la direction est requise.")
    premiere_validation_le = fields.Datetime(
        string="Premiere validation le", readonly=True, copy=False)
    double_validation = fields.Boolean(
        string="Double validation requise",
        compute='_compute_double_validation')
    peut_valider = fields.Boolean(compute='_compute_peut_valider')
    piece_id = fields.Many2one(
        'account.move', string="Piece definitive", copy=False,
        tracking=True, check_company=True,
        help="Facture ou ecriture qui concretise ce flux. Une fois "
             "comptabilisee, elle remplace la saisie dans le plan.")

    commande_id = fields.Many2one(
        'purchase.order', string="Commande", copy=False, tracking=True,
        check_company=True,
        help="Commande fournisseur qui concretise ce flux. Une fois "
             "confirmee, elle remplace la saisie dans le plan.")

    _montant_positif = models.Constraint('CHECK (montant > 0)',
                                         "Le montant doit etre positif ; le "
                                         "sens indique s'il entre ou sort.")

    @api.depends('montant', 'company_id')
    def _compute_double_validation(self):
        for saisie in self:
            palier = self.env['tresorerie.config']._pour_societe(
                saisie.company_id).palier_double_validation
            saisie.double_validation = bool(palier) and \
                saisie.montant >= palier

    @api.depends_context('uid')
    def _compute_peut_valider(self):
        for saisie in self:
            saisie.peut_valider = saisie.state == 'soumise' \
                and saisie.auteur_id != self.env.user \
                and saisie.premiere_validation_par_id != self.env.user \
                and est_valideur(self.env, company=saisie.company_id)

    @api.onchange('rubrique_id')
    def _onchange_rubrique(self):
        if self.rubrique_id and not self.priorite and self.sens == 'sortie':
            self.priorite = self.rubrique_id.priorite

    # ------------------------------------------------------------------
    # Cycle de vie
    # ------------------------------------------------------------------
    def action_soumettre(self):
        for saisie in self:
            if saisie.state != 'brouillon':
                raise UserError(_("Seule une saisie en brouillon se "
                                  "soumet."))
            if not saisie.justificatif_ids:
                raise UserError(_(
                    "Joindre un justificatif a « %s » avant de la "
                    "soumettre.", saisie.name))
            if saisie.sens == 'sortie' and not saisie.priorite:
                raise UserError(_(
                    "Indiquer la priorite de « %s ».", saisie.name))
        self._ecrire_cycle({'state': 'soumise'})
        for saisie in self:
            for valideur in valideurs(self.env, saisie.company_id) \
                    - saisie.auteur_id:
                saisie.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=valideur.id,
                    summary=_("Saisie de tresorerie a valider"))
        return True

    def _verifier_valideur(self):
        for saisie in self:
            if not est_valideur(self.env, company=saisie.company_id):
                raise UserError(_(
                    "Seule la direction (ou son delegue) valide ou refuse "
                    "une saisie de tresorerie."))
            if saisie.auteur_id == self.env.user:
                raise UserError(_(
                    "Autovalidation interdite : « %s » a ete preparee par "
                    "vous. Un autre membre de la direction doit la valider.",
                    saisie.name))
            if saisie.state != 'soumise':
                raise UserError(_("« %s » n'est pas a valider.",
                                  saisie.name))

    def action_valider(self):
        self._verifier_valideur()
        maintenant = fields.Datetime.now()
        for saisie in self:
            if saisie.double_validation and \
                    not saisie.premiere_validation_par_id:
                saisie._ecrire_cycle({
                    'premiere_validation_par_id': self.env.user.id,
                    'premiere_validation_le': maintenant})
                saisie.message_post(body=_(
                    "Premiere validation par %s. Montant au-dela du palier : "
                    "une seconde validation par un autre membre de la "
                    "direction est requise.", self.env.user.name))
                saisie.sudo().activity_feedback(
                    ['mail.mail_activity_data_todo'],
                    user_id=self.env.user.id)
                continue
            if saisie.premiere_validation_par_id == self.env.user:
                raise UserError(_(
                    "Vous avez deja donne la premiere validation de « %s » : "
                    "la seconde revient a un autre membre de la direction.",
                    saisie.name))
            saisie._ecrire_cycle({'state': 'validee',
                                  'valide_par_id': self.env.user.id,
                                  'valide_le': maintenant,
                                  'motif_refus': False})
            saisie.sudo().activity_feedback(['mail.mail_activity_data_todo'])
        return True

    def action_refuser(self, motif=None):
        self._verifier_valideur()
        motif = motif or self.env.context.get('motif_refus')
        if not motif:
            raise UserError(_("Indiquer le motif du refus."))
        self._ecrire_cycle({'state': 'refusee', 'motif_refus': motif,
                            'premiere_validation_par_id': False,
                            'premiere_validation_le': False})
        self.sudo().activity_feedback(['mail.mail_activity_data_todo'])
        return True

    def action_ouvrir_refus(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Refuser la saisie"),
            'res_model': 'tresorerie.saisie.refus',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_saisie_id': self.id},
        }

    def action_brouillon(self):
        for saisie in self:
            if saisie.state not in ('refusee', 'soumise', 'annulee'):
                raise UserError(_(
                    "Une saisie validee ne repasse pas en brouillon : "
                    "l'annuler et en creer une nouvelle."))
        self._ecrire_cycle({'state': 'brouillon', 'valide_par_id': False,
                            'valide_le': False,
                            'premiere_validation_par_id': False,
                            'premiere_validation_le': False})
        return True

    def action_annuler(self):
        validees = self.filtered(lambda s: s.state == 'validee')
        if validees and not a_le_role(self.env, GROUPE_DIRECTION,
                                      validees.company_id):
            raise UserError(_("Seule la direction annule une saisie "
                              "validee."))
        self._ecrire_cycle({'state': 'annulee'})
        return True

    def _ecrire_cycle(self, vals):
        """Change l'etat apres controle des droits de l'utilisateur : seul
        chemin d'ecriture des champs du cycle de vie (le sudo ne se forge pas
        par appel distant, contrairement au contexte)."""
        self.check_access('write')
        return self.sudo().write(vals)

    # ------------------------------------------------------------------
    # Garde-fous
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                for champ in CHAMPS_CYCLE:
                    vals.pop(champ, None)
                vals['auteur_id'] = self.env.uid
        saisies = super().create(vals_list)
        if not self.env.su:
            saisies.filtered(
                lambda s: s.piece_id or s.commande_id)._verifier_piece()
        return saisies

    def write(self, vals):
        if not self.env.su:
            if CHAMPS_CYCLE & set(vals):
                raise UserError(_(
                    "L'etat, l'auteur et la validation d'une saisie ne "
                    "changent que par ses boutons (soumettre, valider, "
                    "refuser, annuler)."))
            champs_metier = set(vals) - CHAMPS_LIBRES
            figees = self.filtered(lambda s: s.state != 'brouillon')
            if champs_metier and figees:
                raise UserError(_(
                    "« %s » n'est plus en brouillon : la repasser en "
                    "brouillon (si elle n'est pas validee) pour la "
                    "modifier.", figees[0].name))
        res = super().write(vals)
        if vals.get('piece_id') or vals.get('commande_id'):
            if not self.env.su:
                self._verifier_piece()
            # La piece ou la commande prend le relais dans le plan.
            self.filtered(
                lambda s: s.state == 'validee'
                and s._remplacee()).sudo().write({'state': 'rapprochee'})
        return res

    def _remplacee(self):
        """Vrai si une facture comptabilisee ou une commande confirmee
        porte desormais ce flux (le plan la compte a sa place)."""
        self.ensure_one()
        return self.piece_id.state == 'posted' or \
            self.commande_id.state == 'purchase'

    def _verifier_piece(self):
        """Rapprocher une saisie la retire du plan : la piece doit concerner
        le meme tiers ; sans tiers, seule la direction rapproche."""
        for saisie in self.filtered(lambda s: s.piece_id or s.commande_id):
            direction = a_le_role(self.env, GROUPE_DIRECTION,
                                  saisie.company_id)
            tiers = saisie.partner_id.commercial_partner_id
            if tiers:
                for piece in saisie.piece_id | saisie.commande_id:
                    if piece.partner_id.commercial_partner_id != tiers:
                        raise UserError(_(
                            "%(piece)s ne concerne pas %(tiers)s : elle ne "
                            "peut pas remplacer la saisie « %(saisie)s ».",
                            piece=piece.display_name,
                            tiers=tiers.display_name, saisie=saisie.name))
            elif not direction:
                raise UserError(_(
                    "La saisie « %s » n'a pas de tiers : seule la direction "
                    "la rapproche d'une piece.", saisie.name))

    def unlink(self):
        if self.filtered(lambda s: s.state not in ('brouillon', 'annulee')):
            raise UserError(_(
                "Seule une saisie en brouillon ou annulee se supprime."))
        return super().unlink()


class TresorerieSaisieRefus(models.TransientModel):
    _name = 'tresorerie.saisie.refus'
    _description = "Refus d'une saisie de tresorerie"

    saisie_id = fields.Many2one('tresorerie.saisie', required=True)
    motif = fields.Text(string="Motif", required=True)

    def action_confirmer(self):
        self.saisie_id.action_refuser(self.motif)
        return {'type': 'ir.actions.act_window_close'}
