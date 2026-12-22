# -*- coding: utf-8 -*-
"""Analyse des ecarts prevu / reel.

Chaque lundi, la semaine ecoulee est comparee a ce qu'en disait la version
figee du lundi precedent : par rubrique, le prevu (tous les flux de la
semaine 1 de cette version) face au reel (mouvements comptabilises sur les
comptes de tresorerie pendant la semaine). Les ecarts significatifs, au sens
des parametres (pourcentage et montant), sont a commenter par le RAF : ces
commentaires nourrissent la fiabilite des prochaines previsions.
"""
from collections import defaultdict
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .tresorerie_config import GROUPE_RAF, a_le_role
from .tresorerie_imprevus import comparer_realise
from .tresorerie_moteur import MOIS, _Calcul


def premier_lundi(jour):
    """Premier lundi du mois de ``jour``."""
    premier = jour.replace(day=1)
    return premier + timedelta(days=(7 - premier.weekday()) % 7)


def fin_de_mois(lundi):
    """Dimanche qui precede le premier lundi du mois suivant : un mois
    d'analyse compte des semaines entieres."""
    return premier_lundi(lundi.replace(day=1) + relativedelta(months=1)) \
        - timedelta(days=1)


def verifier_ecriture_commentaire(records, vals, autorises):
    """Le RAF commente ; les chiffres ne changent que par le calcul."""
    if records.env.su:
        return
    interdits = [champ for champ in vals if champ not in autorises
                 and not champ.startswith(('message_', 'activity_'))]
    if interdits:
        raise AccessError(records.env._(
            "Seul le commentaire d'une analyse des ecarts se modifie ; les "
            "montants viennent du calcul (champs : %s).",
            ", ".join(sorted(interdits))))


class TresorerieEcart(models.Model):
    _name = 'tresorerie.ecart'
    _description = "Analyse des ecarts prevu / reel"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_debut desc, id desc'

    name = fields.Char(string="Analyse", compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', string="Societe",
                                 required=True, readonly=True, index=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    plan_fige_id = fields.Many2one(
        'tresorerie.plan', string="Version de reference", required=True,
        readonly=True, ondelete='restrict',
        domain="[('state', '=', 'fige'), ('company_id', '=', company_id)]",
        help="Version figee dont la premiere semaine sert de prevision.")
    date_debut = fields.Date(string="Semaine du", required=True,
                             readonly=True)
    date_fin = fields.Date(string="Au", required=True, readonly=True)
    date_calcul = fields.Datetime(string="Calculee le", readonly=True)
    ligne_ids = fields.One2many('tresorerie.ecart.ligne', 'ecart_id',
                                string="Ecarts par rubrique")
    solde_prevu = fields.Monetary(string="Solde de fin prevu",
                                  readonly=True)
    solde_reel = fields.Monetary(string="Solde de fin reel", readonly=True)
    ecart_solde = fields.Monetary(string="Ecart de solde",
                                  compute='_compute_totaux', store=True)
    total_prevu = fields.Monetary(string="Flux nets prevus",
                                  compute='_compute_totaux', store=True)
    total_reel = fields.Monetary(string="Flux nets reels",
                                 compute='_compute_totaux', store=True)
    nb_significatifs = fields.Integer(string="Ecarts significatifs",
                                      compute='_compute_totaux', store=True)
    nb_a_commenter = fields.Integer(string="A commenter",
                                    compute='_compute_totaux', store=True)
    commentaire = fields.Text(string="Commentaire general", tracking=True)
    type_periode = fields.Selection(
        [('semaine', "Semaine"), ('mois', "Mois")], string="Periode",
        required=True, readonly=True, default='semaine', index=True)
    imprevu_ids = fields.One2many(
        'tresorerie.ecart.imprevu', 'ecart_id',
        string="Depenses sans prevision et depassements")
    nb_imprevus = fields.Integer(string="Depenses sans prevision",
                                 compute='_compute_imprevus', store=True)
    montant_imprevus = fields.Monetary(
        string="Montant sans prevision", compute='_compute_imprevus',
        store=True)

    _semaine_unique = models.Constraint(
        'unique(company_id, type_periode, date_debut)',
        "Une seule analyse des ecarts par societe et par periode.")

    @api.depends('date_debut', 'date_fin', 'type_periode')
    def _compute_name(self):
        for ecart in self:
            if not (ecart.date_debut and ecart.date_fin):
                ecart.name = _("Analyse")
                continue
            valeurs = {'du': ecart.date_debut.strftime('%d/%m/%Y'),
                       'au': ecart.date_fin.strftime('%d/%m/%Y')}
            if ecart.type_periode == 'mois':
                ecart.name = _(
                    "Mois de %(mois)s (du %(du)s au %(au)s)",
                    mois="%s %s" % (MOIS[ecart.date_debut.month - 1].lower(),
                                    ecart.date_debut.year), **valeurs)
            else:
                ecart.name = _("Semaine du %(du)s au %(au)s", **valeurs)

    @api.depends('imprevu_ids.type', 'imprevu_ids.montant')
    def _compute_imprevus(self):
        for ecart in self:
            sans = ecart.imprevu_ids.filtered(lambda i: i.type == 'imprevu')
            ecart.nb_imprevus = len(sans)
            ecart.montant_imprevus = sum(sans.mapped('montant'))

    @api.depends('ligne_ids.prevu', 'ligne_ids.reel',
                 'ligne_ids.significatif', 'ligne_ids.commentaire',
                 'solde_prevu', 'solde_reel')
    def _compute_totaux(self):
        for ecart in self:
            lignes = ecart.ligne_ids
            ecart.total_prevu = sum(lignes.mapped('prevu'))
            ecart.total_reel = sum(lignes.mapped('reel'))
            ecart.ecart_solde = ecart.solde_reel - ecart.solde_prevu
            significatives = lignes.filtered('significatif')
            ecart.nb_significatifs = len(significatives)
            ecart.nb_a_commenter = len(significatives.filtered(
                lambda l: not (l.commentaire or '').strip()))

    # ------------------------------------------------------------------
    # Calcul
    # ------------------------------------------------------------------
    @api.model
    def _analyser_semaine_ecoulee(self, company, lundi_courant):
        """Tache du lundi : analyse la semaine precedente si la version du
        lundi correspondant existe et n'a pas encore ete analysee."""
        debut = lundi_courant - timedelta(days=7)
        return self._analyser_periode(company, debut,
                                      debut + timedelta(days=6), 'semaine')

    @api.model
    def _analyser_mois_ecoule(self, company, lundi_courant):
        """Le premier lundi d'un mois : compare le mois precedent a la
        version figee de son premier lundi."""
        if lundi_courant != premier_lundi(lundi_courant):
            return self.browse()
        debut = premier_lundi(lundi_courant.replace(day=1)
                              - timedelta(days=1))
        return self._analyser_periode(company, debut, fin_de_mois(debut),
                                      'mois')

    @api.model
    def _analyser_periode(self, company, debut, fin, type_periode):
        if self.sudo().search_count([
                ('company_id', '=', company.id),
                ('type_periode', '=', type_periode),
                ('date_debut', '=', debut)]):
            return self.browse()
        fige = self.env['tresorerie.plan'].sudo().search([
            ('company_id', '=', company.id), ('state', '=', 'fige'),
            ('date_debut', '=', debut)],
            # La version du lundi d'abord ('lundi' < 'manuel'), a defaut la
            # premiere version manuelle de la semaine.
            order="type_gel, date_calcul, id", limit=1)
        # Une version dont l'horizon s'arrete avant la fin du mois ne prevoit
        # pas tout le mois : rien a comparer.
        if not fige or fige.date_fin < fin:
            return self.browse()
        ecart = self.sudo().with_context(mail_create_nolog=True).create({
            'company_id': company.id, 'plan_fige_id': fige.id,
            'type_periode': type_periode,
            'date_debut': debut, 'date_fin': fin})
        ecart._calculer()
        if ecart.nb_a_commenter or ecart.nb_imprevus:
            note = _("%(nb)s ecart(s) significatif(s) a commenter et "
                     "%(sans)s depense(s) sans prevision : %(periode)s.",
                     nb=ecart.nb_a_commenter, sans=ecart.nb_imprevus,
                     periode=ecart.name)
            for user in fige._destinataires_alertes():
                ecart.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=user.id,
                    summary=_("Commenter les ecarts de tresorerie"),
                    note=note)
        return ecart

    @api.model
    def action_nouvelle_analyse(self, fige_id=None, type_periode='semaine'):
        """Analyse a la demande d'une version figee : sa premiere semaine,
        ou le mois quand elle est du premier lundi du mois."""
        fige = self.env['tresorerie.plan'].browse(fige_id).exists()
        if not a_le_role(self.env, GROUPE_RAF, fige.company_id):
            raise UserError(_("Seuls le RAF et la direction lancent une "
                              "analyse des ecarts."))
        if not fige or fige.state != 'fige':
            raise UserError(_("Choisir une version figee du plan."))
        if type_periode == 'mois':
            if fige.date_debut != premier_lundi(fige.date_debut):
                raise UserError(_(
                    "La comparaison d'un mois part de la version de son "
                    "premier lundi."))
            fin = fin_de_mois(fige.date_debut)
            if fige.date_fin < fin:
                raise UserError(_(
                    "Cette version s'arrete au %(fin)s : son horizon est trop "
                    "court pour comparer tout le mois. Prevoir au moins 5 "
                    "semaines dans les parametres.",
                    fin=fige.date_fin.strftime('%d/%m/%Y')))
        else:
            type_periode = 'semaine'
            fin = fige.date_debut + timedelta(days=6)
        aujourdhui = self.env['tresorerie.plan']._tdb_aujourdhui(
            fige.company_id)
        if fin >= aujourdhui:
            raise UserError(_(
                "La periode du %(du)s au %(au)s n'est pas terminee : "
                "l'analyse se fait le lundi suivant.",
                du=fige.date_debut.strftime('%d/%m/%Y'),
                au=fin.strftime('%d/%m/%Y')))
        ecart = self.sudo().search([('company_id', '=', fige.company_id.id),
                                    ('type_periode', '=', type_periode),
                                    ('date_debut', '=', fige.date_debut)],
                                   limit=1)
        if ecart:
            ecart.plan_fige_id = fige
        else:
            ecart = self.sudo().create({
                'company_id': fige.company_id.id, 'plan_fige_id': fige.id,
                'type_periode': type_periode,
                'date_debut': fige.date_debut, 'date_fin': fin})
        ecart._calculer()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': ecart.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }

    def action_recalculer(self):
        if not a_le_role(self.env, GROUPE_RAF, self.company_id):
            raise UserError(_("Seuls le RAF et la direction recalculent une "
                              "analyse des ecarts."))
        self.sudo()._calculer()
        return True

    def _calculer(self):
        for ecart in self:
            ecart._calculer_un()

    def _calculer_un(self):
        self.ensure_one()
        fige = self.plan_fige_id
        config = self.env['tresorerie.config']._pour_societe(self.company_id)
        # Prevu : tous les flux de la periode dans la version figee.
        prevus = defaultdict(float)
        for flux in fige.flux_ids.filtered(
                lambda f: self.date_debut <= f.date <= self.date_fin):
            prevus[flux.rubrique_id] += flux.montant
        derniere = self.date_fin - timedelta(days=6)
        semaine = fige.semaine_ids.filtered(
            lambda s: s.date_debut == derniere)[:1]
        # Reel : mouvements comptabilises sur les comptes de tresorerie, par
        # le meme moteur que le plan, « au » dimanche de chaque semaine.
        mouvements = []
        lundi = self.date_debut
        while lundi <= self.date_fin:
            dimanche = lundi + timedelta(days=6)
            calcul = _Calcul(fige.sudo().with_company(self.company_id)
                             .with_context(tresorerie_aujourdhui=dimanche,
                                           tresorerie_simulation=False))
            calcul.comptes_et_soldes()
            deja = len(calcul.flux)
            calcul.realises()
            mouvements += [f for f in calcul.flux[deja:]
                           if lundi <= f['date'] <= dimanche]
            lundi += timedelta(days=7)
        reels = defaultdict(float)
        for flux in mouvements:
            reels[flux['rubrique_id']] += flux['montant']
        constats = comparer_realise(
            fige, mouvements, self.date_debut, self.date_fin,
            config.depassement_pct or 0.0, config.imprevu_montant or 0.0)
        Rubrique = self.env['tresorerie.rubrique'].sudo()
        rubriques = set(prevus) | {Rubrique.browse(r) for r in reels}
        lignes = []
        for rubrique in sorted(rubriques, key=lambda r: (r.sequence, r.id)):
            prevu = prevus.get(rubrique, 0.0)
            reel = reels.get(rubrique.id, 0.0)
            ecart_montant = reel - prevu
            pct = abs(ecart_montant) / abs(prevu) * 100.0 if prevu else \
                (100.0 if reel else 0.0)
            significatif = abs(ecart_montant) >= (config.ecart_montant or 0) \
                and pct >= (config.ecart_pct or 0)
            lignes.append({
                'rubrique_id': rubrique.id, 'prevu': prevu, 'reel': reel,
                'ecart_pct': pct, 'significatif': significatif,
            })
        anciens = {l.rubrique_id.id: l.commentaire
                   for l in self.ligne_ids if l.commentaire}
        for ligne in lignes:
            ligne['commentaire'] = anciens.get(ligne['rubrique_id'], False)
        # Les explications du RAF survivent a un nouveau calcul.
        notes = {(i.type, i.date, i.partner_id.id, i.libelle): i.commentaire
                 for i in self.imprevu_ids if i.commentaire}
        imprevus = []
        for constat in constats:
            constat['commentaire'] = notes.get((
                constat['type'], constat['date'],
                constat['partner_id'] or False, constat['libelle']), False)
            imprevus.append(constat)
        self.ligne_ids.unlink()
        self.imprevu_ids.unlink()
        self.write({
            'ligne_ids': [(0, 0, l) for l in lignes],
            'imprevu_ids': [(0, 0, i) for i in imprevus],
            'solde_prevu': semaine.solde_final if semaine else 0.0,
            'solde_reel': calcul.tresorerie,
            'date_calcul': fields.Datetime.now(),
        })

    def write(self, vals):
        # Les lignes passent par le formulaire (commentaires) : leur propre
        # ``write`` verifie qu'on ne touche qu'au commentaire.
        verifier_ecriture_commentaire(
            self, vals, {'commentaire', 'ligne_ids', 'imprevu_ids'})
        return super().write(vals)


class TresoreriePlanEcart(models.Model):
    _inherit = 'tresorerie.plan'

    est_premier_lundi = fields.Boolean(
        string="Version du premier lundi du mois",
        compute='_compute_est_premier_lundi')

    @api.depends('state', 'date_debut')
    def _compute_est_premier_lundi(self):
        for plan in self:
            plan.est_premier_lundi = bool(
                plan.state == 'fige' and plan.date_debut
                and plan.date_debut == premier_lundi(plan.date_debut))

    def action_analyser_ecarts(self):
        self.ensure_one()
        return self.env['tresorerie.ecart'].action_nouvelle_analyse(self.id)

    def action_analyser_mois(self):
        self.ensure_one()
        return self.env['tresorerie.ecart'].action_nouvelle_analyse(
            self.id, 'mois')


class TresorerieEcartLigne(models.Model):
    _name = 'tresorerie.ecart.ligne'
    _description = "Ecart prevu / reel par rubrique"
    _order = 'significatif desc, sequence, id'

    ecart_id = fields.Many2one('tresorerie.ecart', string="Analyse",
                               required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='ecart_id.company_id', store=True)
    currency_id = fields.Many2one(related='ecart_id.currency_id')
    rubrique_id = fields.Many2one('tresorerie.rubrique', string="Rubrique",
                                  required=True, ondelete='restrict')
    sequence = fields.Integer(related='rubrique_id.sequence', store=True)
    prevu = fields.Monetary(string="Prevu", readonly=True)
    reel = fields.Monetary(string="Reel", readonly=True)
    ecart = fields.Monetary(string="Ecart", compute='_compute_ecart',
                            store=True)
    ecart_pct = fields.Float(string="Ecart %", readonly=True,
                             digits=(16, 1))
    significatif = fields.Boolean(string="Significatif", readonly=True)
    commentaire = fields.Text(
        string="Explication",
        help="Pourquoi le reel s'ecarte du prevu (retard client, depense "
             "non prevue, prevision des ventes trop optimiste...).")

    @api.depends('prevu', 'reel')
    def _compute_ecart(self):
        for ligne in self:
            ligne.ecart = ligne.reel - ligne.prevu

    def write(self, vals):
        verifier_ecriture_commentaire(self, vals, {'commentaire'})
        return super().write(vals)
