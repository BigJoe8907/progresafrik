# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

GROUPE_DIRECTION = 'plan_tresorerie.group_tresorerie_direction'
GROUPE_RAF = 'plan_tresorerie.group_tresorerie_raf'
GROUPE_LECTURE = 'plan_tresorerie.group_tresorerie_lecture'

NIVEAUX = {'lecture': 1, 'raf': 2, 'direction': 3}
NIVEAU_GROUPE = {GROUPE_LECTURE: 1, GROUPE_RAF: 2, GROUPE_DIRECTION: 3}


def niveau(env, user=None, company=None):
    """Niveau de tresorerie de ``user`` dans ``company`` : 0 aucun,
    1 lecture, 2 RAF, 3 direction.

    Le groupe Odoo donne le niveau maximal ; les roles par societe
    (``tresorerie.habilitation``), s'il y en a, le limitent societe par
    societe : sans ligne pour une societe, aucun acces a sa tresorerie."""
    user = user or env.user
    company = company or env.company
    maximum = 0
    for groupe, valeur in NIVEAU_GROUPE.items():
        if valeur > maximum and user.has_group(groupe):
            maximum = valeur
    if not maximum or company not in user.sudo().company_ids:
        return 0
    lignes = user.sudo().tresorerie_habilitation_ids
    if not lignes:
        return maximum
    ligne = lignes.filtered(lambda h: h.company_id == company)[:1]
    return min(maximum, NIVEAUX[ligne.role]) if ligne else 0


def a_le_role(env, groupe, companies=None, user=None):
    """Vrai si ``user`` a au moins le role de ``groupe`` dans chacune des
    ``companies`` (par defaut la societe courante)."""
    requis = NIVEAU_GROUPE[groupe]
    return all(niveau(env, user, company) >= requis
               for company in (companies or env.company))


def _delegations_valables(env, delegations):
    """Une delegation ne survit pas aux roles qui la fondent : le delegant
    est encore de la direction de la societe, le delegue y a encore au moins
    le role RAF."""
    return delegations.filtered(
        lambda d: a_le_role(env, GROUPE_DIRECTION, d.company_id,
                            d.delegant_id)
        and a_le_role(env, GROUPE_RAF, d.company_id, d.delegataire_id))


def delegations_actives(env, user=None, company=None, jour=None):
    """Delegations de validation en vigueur pour ``user`` (delegataire)."""
    user = user or env.user
    company = company or env.company
    jour = jour or fields.Date.context_today(env['res.users'].with_user(user))
    return _delegations_valables(env, env['tresorerie.delegation'].sudo()
                                 .search([
                                     ('delegataire_id', '=', user.id),
                                     ('company_id', '=', company.id),
                                     ('date_debut', '<=', jour),
                                     ('date_fin', '>=', jour)]))


def est_valideur(env, user=None, company=None):
    """Vrai si ``user`` decide pour la direction : il en est membre, ou il
    est son delegue a ce jour."""
    user = user or env.user
    if a_le_role(env, GROUPE_DIRECTION, company, user):
        return True
    return bool(delegations_actives(env, user, company))


def valideurs(env, company=None):
    """Membres de la direction de ``company`` et delegues en vigueur."""
    company = company or env.company
    direction = env.ref(GROUPE_DIRECTION).sudo().user_ids.filtered(
        lambda u: company in u.company_ids
        and a_le_role(env, GROUPE_DIRECTION, company, u))
    jour = fields.Date.context_today(env['res.users'])
    delegues = _delegations_valables(
        env, env['tresorerie.delegation'].sudo().search([
            ('company_id', '=', company.id),
            ('date_debut', '<=', jour), ('date_fin', '>=', jour),
        ])).delegataire_id
    return direction | delegues


class TresorerieSocieteMixin(models.AbstractModel):
    """Odoo verifie le droit d'ecriture avant la modification seulement :
    sans ce controle, une fiche creee dans une societe permise pourrait
    etre deplacee dans une autre ou l'utilisateur n'a pas le role."""
    _name = 'tresorerie.societe.mixin'
    _description = "Droit d'ecriture dans la societe d'arrivee"

    def write(self, vals):
        resultat = super().write(vals)
        if not self.env.su and {'company_id', 'compte_id', 'scenario_id',
                                'config_id'} & set(vals):
            self.check_access('write')
        return resultat


class TresorerieConfig(models.Model):
    """Parametres du plan, un enregistrement par societe.

    Modele distinct de res.company : la direction regle les seuils sans
    avoir besoin des droits d'administration, et chaque modification est
    journalisee (auteur, date, valeur avant / apres).
    """
    _name = 'tresorerie.config'
    _description = "Parametres du plan de tresorerie"
    _inherit = ['tresorerie.societe.mixin', 'mail.thread']
    _rec_name = 'company_id'

    company_id = fields.Many2one(
        'res.company', string="Societe", required=True, index=True,
        default=lambda self: self.env.company, ondelete='cascade')
    currency_id = fields.Many2one(related='company_id.currency_id')

    seuil_alerte = fields.Monetary(
        string="Seuil d'alerte hebdomadaire", tracking=True,
        help="Un solde de fin de semaine inferieur a ce seuil declenche une "
             "alerte. A confirmer par la direction avant mise en service.")
    seuil_confirme = fields.Boolean(
        string="Seuil confirme par la direction", tracking=True)
    nb_observations = fields.Integer(
        string="Observations retenues par jour de semaine", default=8,
        tracking=True)
    semaines_historique = fields.Integer(
        string="Profondeur maximale de l'historique (semaines)", default=26,
        tracking=True,
        help="On remonte au plus loin de ce nombre de semaines pour trouver "
             "les observations comparables.")
    taux_eur = fields.Float(
        string="Conversion EUR -> F CFA", digits=(12, 3), default=655.957,
        tracking=True)
    jours_releve_max = fields.Integer(
        string="Releve bancaire trop ancien apres (jours)", default=7,
        tracking=True)
    jours_cheque_max = fields.Integer(
        string="Cheque en attente signale apres (jours)", default=30,
        tracking=True)
    jours_transit_max = fields.Integer(
        string="Fonds en transit non retenus apres (jours)", default=30,
        tracking=True,
        help="Un encaissement en attente plus ancien n'est plus compte dans "
             "la tresorerie : il est signale comme reliquat a apurer.")
    jours_commande_max = fields.Integer(
        string="Commande non facturee ecartee apres (jours)", default=90,
        tracking=True,
        help="Commande confirmee plus ancienne, sans facture : elle sort de "
             "la prevision active et apparait dans les donnees a apurer.")
    delai_paiement_defaut = fields.Integer(
        string="Delai fournisseur par defaut (jours)", default=30,
        tracking=True,
        help="Utilise pour une commande dont le fournisseur n'a pas de "
             "conditions de paiement.")
    creances_echues = fields.Selection(
        [('semaine1', "Prevues en semaine 1"),
         ('exclure', "Hors prevision active (listees)")],
        string="Creances clients echues", default='semaine1', required=True,
        tracking=True)
    ecart_pct = fields.Float(
        string="Ecart a commenter au-dela de (%)", default=10.0,
        tracking=True)
    ecart_montant = fields.Monetary(
        string="... et au-dela de (montant)", default=500000.0,
        tracking=True)

    # --- Horizon et seuils -------------------------------------------------
    nb_semaines = fields.Integer(
        string="Horizon du plan (semaines)", default=13, tracking=True,
        help="Nombre de semaines calculees, semaine en cours comprise "
             "(4 a 52). 13 semaines = un trimestre glissant ; 52 donne une "
             "vue sur l'annee, regroupee aussi par mois.")
    seuil_periode_ids = fields.One2many(
        'tresorerie.seuil.periode', 'config_id',
        string="Seuils par periode",
        help="Sur ces periodes, le seuil remplace le seuil hebdomadaire "
             "(par exemple plus haut avant les paies ou en fin d'annee).")

    # --- Circuit de validation --------------------------------------------
    palier_double_validation = fields.Monetary(
        string="Double validation a partir de", tracking=True,
        help="Une saisie exceptionnelle d'un montant egal ou superieur doit "
             "etre validee par deux membres differents de la direction (ou "
             "leurs delegues). Zero : une seule validation.")
    report_max_jours = fields.Integer(
        string="Report maximal propose par l'assistant (jours)", default=30,
        tracking=True,
        help="L'assistant d'arbitrage ne propose jamais de decaler un "
             "paiement au-dela de ce nombre de jours apres son echeance.")

    # --- Fiabilite des previsions ------------------------------------------
    delais_clients = fields.Boolean(
        string="Utiliser le delai de paiement observe des clients",
        tracking=True,
        help="Une creance est prevue a son echeance augmentee du retard "
             "moyen que ce client a eu sur ses factures payees des 12 "
             "derniers mois (au moins 3 factures).")
    inhabituel_facteur = fields.Float(
        string="Facture atypique au-dela de (x la mediane)", default=3.0,
        tracking=True,
        help="Une facture fournisseur superieure a ce multiple de la "
             "mediane des factures du meme fournisseur (12 mois, au moins 5 "
             "factures) est signalee.")
    inhabituel_nouveau = fields.Monetary(
        string="Nouveau fournisseur signale au-dela de", tracking=True,
        help="Premiere facture d'un fournisseur (moins de 30 jours) d'un "
             "montant egal ou superieur : signalee. Zero : pas de controle.")

    # --- Diffusion -----------------------------------------------------------
    alertes_actives = fields.Boolean(
        string="Envoyer les alertes", default=True, tracking=True,
        help="Apres chaque calcul, une nouvelle alerte bloquante, une date "
             "de tension qui avance ou des reports en attente de "
             "validation sont notifies (activite et courriel).")
    alertes_user_ids = fields.Many2many(
        'res.users', 'tresorerie_config_alerte_user_rel', 'config_id',
        'user_id', string="Destinataires des alertes",
        help="Vide : le RAF et la direction de la societe.")
    synthese_lundi = fields.Boolean(
        string="Envoyer la synthese du lundi", default=True, tracking=True,
        help="Apres le gel du lundi 8 h, la synthese de la semaine est "
             "envoyee aux destinataires des alertes.")

    # --- Intelligence artificielle ------------------------------------------
    ia_active = fields.Boolean(
        string="Utiliser l'IA (Claude)", tracking=True,
        help="Redaction de la synthese et explication des propositions "
             "d'arbitrage. Les chiffres viennent toujours du calcul ; l'IA "
             "ne fait que les commenter. Des donnees financieres sont "
             "envoyees au service Anthropic : accord ecrit de la societe "
             "requis.")
    ia_anonymiser = fields.Boolean(
        string="Masquer le nom des tiers", default=True, tracking=True,
        help="Les tiers sont remplaces par « Tiers 1 », « Tiers 2 »... "
             "avant l'envoi, puis retablis dans le texte recu.")
    ia_modele = fields.Char(string="Modele", default='claude-opus-5-5',
                            tracking=True)

    _societe_unique = models.Constraint(
        'UNIQUE(company_id)',
        "Les parametres du plan de tresorerie existent deja pour cette "
        "societe.")

    @api.constrains('nb_observations', 'semaines_historique', 'taux_eur',
                    'nb_semaines', 'palier_double_validation',
                    'report_max_jours', 'inhabituel_facteur')
    def _check_valeurs(self):
        for config in self:
            if not 4 <= config.nb_semaines <= 52:
                raise ValidationError(_(
                    "L'horizon du plan va de 4 a 52 semaines."))
            if config.palier_double_validation < 0:
                raise ValidationError(_(
                    "Le palier de double validation ne peut pas etre "
                    "negatif."))
            if config.report_max_jours < 1:
                raise ValidationError(_(
                    "Le report maximal doit etre d'au moins un jour."))
            if config.inhabituel_facteur <= 1:
                raise ValidationError(_(
                    "Le facteur de facture atypique doit depasser 1."))
            if config.nb_observations < 1:
                raise ValidationError(_(
                    "Il faut au moins une observation par jour de semaine."))
            if config.semaines_historique < config.nb_observations:
                raise ValidationError(_(
                    "L'historique doit couvrir au moins autant de semaines "
                    "que d'observations retenues."))
            if config.taux_eur <= 0:
                raise ValidationError(_("Le taux EUR doit etre positif."))

    @api.model
    def _pour_societe(self, company):
        """Parametres de ``company``, crees avec les valeurs par defaut."""
        config = self.sudo().search([('company_id', '=', company.id)],
                                    limit=1)
        if not config:
            config = self.sudo().create({'company_id': company.id})
        return config

    def seuil_au(self, jour):
        """Seuil applicable a ``jour`` : le plus eleve des seuils de periode
        qui le couvrent, sinon le seuil hebdomadaire."""
        self.ensure_one()
        montants = [p.montant for p in self.seuil_periode_ids
                    if p.date_debut <= jour <= p.date_fin]
        return max(montants) if montants else self.seuil_alerte

    def write(self, vals):
        if not self.env.su and not a_le_role(self.env, GROUPE_DIRECTION,
                                             self.company_id):
            raise ValidationError(_(
                "Seule la direction regle les parametres du plan de "
                "tresorerie (seuils, calendrier, delais)."))
        return super().write(vals)
