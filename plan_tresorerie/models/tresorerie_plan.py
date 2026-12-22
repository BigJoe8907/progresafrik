# -*- coding: utf-8 -*-
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .tresorerie_compte import FIABILITE, TYPES_COMPTE
from .tresorerie_config import (
    GROUPE_DIRECTION, GROUPE_RAF, a_le_role, est_valideur)
from .tresorerie_imprevus import refs_des_flux
from .tresorerie_rubrique import PRIORITES

_logger = logging.getLogger(__name__)

ETATS_FLUX = [
    ('prevu', "Prevu"),
    ('engage', "Engage"),
    ('realise', "Realise"),
]

STATUTS_JOUR = [
    ('cloture', "Cloture"),
    ('en_cours', "Caisse ouverte"),
    ('a_prevoir', "A prevoir"),
]

CATEGORIES_ANOMALIE = [
    ('configuration', "Configuration"),
    ('releve', "Releve bancaire"),
    ('cheque_ancien', "Emis en attente ancien"),
    ('transit_ancien', "Transit ancien"),
    ('compte_non_suivi', "Compte non suivi"),
    ('caisse_ouverte', "Caisse non cloturee"),
    ('historique', "Historique des ventes"),
    ('commande_ancienne', "Commande ancienne"),
    ('litige', "Facture en litige"),
    ('report', "Echeances et reports"),
    ('avance', "Avance non lettree"),
    ('saisie', "Saisie"),
    ('solde_negatif', "Solde journalier negatif"),
    ('sous_seuil', "Sous le seuil"),
    ('inhabituel', "Facture inhabituelle"),
    ('imprevu', "Paiement imprevu ou superieur a la prevision"),
]

# Pieces dont la date de reglement se propose et se valide (arbitrage).
MODELES_REPORTABLES = ('account.move', 'purchase.order')

COLONNES_TECHNIQUES = ('id', 'create_uid', 'create_date', 'write_uid',
                       'write_date', 'plan_id', 'display_name')

GRAVITES = [
    ('info', "Information"),
    ('attention', "Attention"),
    ('bloquant', "Bloquant"),
]


class TresoreriePlan(models.Model):
    """Une version du plan de tresorerie.

    * « courant » : une par societe, recalculee a la demande ;
    * « fige » : copie du lundi 8 h (ou a la demande de la direction),
      jamais modifiable ni supprimable.

    Les lignes du plan ne se saisissent pas : elles sont toutes produites
    par le calcul a partir de leurs sources, auxquelles chacune renvoie.
    """
    _name = 'tresorerie.plan'
    _description = "Plan de tresorerie"
    _order = 'state, date_calcul desc, id desc'

    name = fields.Char(string="Version", required=True, readonly=True)
    company_id = fields.Many2one('res.company', string="Societe",
                                 required=True, readonly=True, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    state = fields.Selection(
        [('courant', "Courant"), ('fige', "Fige")],
        string="Etat", required=True, default='courant', readonly=True)
    date_ref = fields.Date(string="Date du calcul", readonly=True)
    date_debut = fields.Date(string="Du", readonly=True,
                             help="Lundi de la semaine en cours.")
    date_fin = fields.Date(string="Au", readonly=True,
                           help="Dimanche de la derniere semaine.")
    nb_semaines = fields.Integer(string="Horizon (semaines)", readonly=True,
                                 default=13)
    date_calcul = fields.Datetime(string="Calcule le", readonly=True)
    calcule_par_id = fields.Many2one('res.users', string="Calcule par",
                                     readonly=True)
    origine_id = fields.Many2one('tresorerie.plan', string="Fige depuis",
                                 readonly=True)
    type_gel = fields.Selection(
        [('lundi', "Gel du lundi 8 h"), ('manuel', "Gel a la demande")],
        string="Gel", readonly=True)

    seuil_alerte = fields.Monetary(string="Seuil d'alerte", readonly=True)
    seuil_confirme = fields.Boolean(string="Seuil confirme", readonly=True)
    tresorerie_actuelle = fields.Monetary(
        string="Tresorerie a l'instant", readonly=True,
        help="Disponible des comptes retenus + fonds en transit recents.")
    plafond_total = fields.Monetary(string="Lignes de credit confirmees",
                                    readonly=True)
    capacite_actuelle = fields.Monetary(string="Capacite de paiement",
                                        readonly=True)
    solde_debut = fields.Monetary(string="Solde au debut de la semaine",
                                  readonly=True)
    solde_fin = fields.Monetary(string="Solde en fin de 13e semaine",
                                readonly=True)
    tension_date = fields.Date(
        string="Premiere date de tension", readonly=True,
        help="Premier jour ou le solde projete devient negatif : une "
             "echeance risque de ne plus etre couverte.")
    tension_motif = fields.Char(string="Tension", readonly=True)
    hypotheses = fields.Html(string="Hypotheses", readonly=True,
                             sanitize=True)
    note_semaine = fields.Text(
        string="Note de la semaine", readonly=True,
        help="Commentaire du RAF pour la direction. Conserve dans la version "
             "figee du lundi, efface quand le plan passe a la semaine "
             "suivante.")
    note_semaine_du = fields.Date(string="Note de la semaine du",
                                  readonly=True)
    note_par_id = fields.Many2one('res.users', string="Note redigee par",
                                  readonly=True)

    flux_ids = fields.One2many('tresorerie.flux', 'plan_id',
                               string="Flux", readonly=True)
    semaine_ids = fields.One2many(
        'tresorerie.plan.periode', 'plan_id', string="Semaines",
        domain=[('type', '=', 'semaine')], readonly=True)
    mois_ids = fields.One2many(
        'tresorerie.plan.periode', 'plan_id', string="Mois",
        domain=[('type', '=', 'mois')], readonly=True)
    jour_ids = fields.One2many(
        'tresorerie.plan.periode', 'plan_id', string="14 jours",
        domain=[('type', '=', 'jour')], readonly=True)
    compte_ids = fields.One2many('tresorerie.plan.compte', 'plan_id',
                                 string="Soldes par compte", readonly=True)
    anomalie_ids = fields.One2many('tresorerie.anomalie', 'plan_id',
                                   string="Donnees manquantes et alertes",
                                   readonly=True)
    nb_flux = fields.Integer(compute='_compute_nb')
    nb_anomalies = fields.Integer(compute='_compute_nb')
    nb_bloquantes = fields.Integer(compute='_compute_nb')

    _courant_unique = models.UniqueIndex(
        "(company_id) WHERE state = 'courant'",
        "Il ne peut y avoir qu'un plan courant par societe.")

    def _compute_nb(self):
        for plan in self:
            plan.nb_flux = len(plan.flux_ids)
            plan.nb_anomalies = len(plan.anomalie_ids)
            plan.nb_bloquantes = len(plan.anomalie_ids.filtered(
                lambda a: a.gravite == 'bloquant'))

    # ------------------------------------------------------------------
    # Immutabilite des versions figees
    # ------------------------------------------------------------------
    def _autorise_fige(self):
        return self.env.context.get('tresorerie_creation_fige')

    def write(self, vals):
        if self.filtered(lambda p: p.state == 'fige') and \
                not self._autorise_fige():
            raise UserError(_(
                "Une version figee du plan de tresorerie ne se modifie "
                "pas."))
        return super().write(vals)

    def unlink(self):
        if self.filtered(lambda p: p.state == 'fige'):
            raise UserError(_(
                "Une version figee du plan de tresorerie ne se supprime "
                "pas."))
        return super().unlink()

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    @api.model
    def _plan_courant(self, company, recalculer=True):
        plan = self.sudo().search([('company_id', '=', company.id),
                                   ('state', '=', 'courant')], limit=1)
        if not plan:
            plan = self.sudo().with_context(
                mail_create_nolog=True, mail_create_nosubscribe=True,
                tracking_disable=True).create({
                    'name': _("Plan courant"),
                    'company_id': company.id,
                })
            recalculer = True
        if recalculer:
            plan._calculer()
        return plan

    @api.model
    def action_ouvrir_courant(self):
        """Menu « Plan de tresorerie » : recalcule et ouvre le plan."""
        if not a_le_role(self.env, GROUPE_RAF):
            # Lecture seule : on montre le dernier calcul, sans le refaire.
            plan = self.search([('company_id', '=', self.env.company.id),
                                ('state', '=', 'courant')], limit=1)
            if not plan:
                raise UserError(_(
                    "Le plan n'a pas encore ete calcule pour cette "
                    "societe."))
        else:
            plan = self._plan_courant(self.env.company)
        return {
            'type': 'ir.actions.act_window',
            'name': _("Plan de tresorerie"),
            'res_model': 'tresorerie.plan',
            'res_id': plan.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
        }

    def action_actualiser(self):
        if not a_le_role(self.env, GROUPE_RAF, self.company_id):
            raise UserError(_("Vous n'avez pas le droit de recalculer le "
                              "plan."))
        for plan in self:
            if plan.state != 'courant':
                raise UserError(_("Une version figee ne se recalcule "
                                  "pas."))
            plan.sudo()._calculer()
        return True

    def action_figer(self):
        if not a_le_role(self.env, GROUPE_DIRECTION, self.company_id):
            raise UserError(_("Seule la direction fige une version du "
                              "plan."))
        self.ensure_one()
        if self.state != 'courant':
            raise UserError(_("Cette version est deja figee."))
        self.sudo()._calculer()
        fige = self.sudo()._copier_fige('manuel', _(
            "Version du %(date)s (figee par %(user)s)",
              date=fields.Datetime.context_timestamp(
                  self, fields.Datetime.now()).strftime('%d/%m/%Y %H:%M'),
              user=self.env.user.name))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'tresorerie.plan',
            'res_id': fige.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }

    def _copier_fige(self, type_gel, nom):
        """Copie integrale (en-tete, flux, periodes, soldes, alertes)."""
        self.ensure_one()
        enfants = {
            'flux_ids': 'tresorerie.flux',
            'semaine_ids': 'tresorerie.plan.periode',
            'jour_ids': 'tresorerie.plan.periode',
            'mois_ids': 'tresorerie.plan.periode',
            'compte_ids': 'tresorerie.plan.compte',
            'anomalie_ids': 'tresorerie.anomalie',
        }
        vals = {
            'name': nom,
            'state': 'fige',
            'type_gel': type_gel,
            'origine_id': self.id,
        }
        champs_entete = [
            'company_id', 'date_ref', 'date_debut', 'date_fin', 'nb_semaines',
            'date_calcul', 'calcule_par_id', 'seuil_alerte', 'seuil_confirme',
            'tresorerie_actuelle', 'plafond_total', 'capacite_actuelle',
            'solde_debut', 'solde_fin', 'tension_date', 'tension_motif',
            'hypotheses', 'note_semaine', 'note_semaine_du', 'note_par_id',
            'synthese', 'synthese_le', 'synthese_source']
        for champ in champs_entete:
            valeur = self[champ]
            vals[champ] = valeur.id if isinstance(valeur, models.BaseModel) \
                else valeur
        for champ, modele in enfants.items():
            vals[champ] = [(0, 0, v) for v in
                           self.env[modele]._valeurs_copie(self[champ])]
        return self.with_context(
            tresorerie_creation_fige=True, mail_create_nolog=True,
            mail_create_nosubscribe=True, tracking_disable=True).create(vals)

    @api.model
    def _etape_cron_terminee(self):
        """Valide le travail d'une societe quand on tourne en tache
        planifiee : l'echec de la suivante ne l'annule pas, et les verrous
        sont relaches avant un eventuel appel externe."""
        if self.env.context.get('ir_cron_progress_id'):
            self.env['ir.cron']._commit_progress(1)

    @api.model
    def _cron_figer_lundi(self):
        """Lundi 8 h (Cotonou) : fige les 13 semaines de chaque societe
        avant que la fenetre de calcul des ventes ne glisse. Chaque societe
        est traitee a part ; les suites du gel (synthese, analyse des
        ecarts) ne peuvent pas annuler le gel lui-meme."""
        for company in self.env['res.company'].search([]):
            comptes = self.env['tresorerie.compte'].sudo().search_count(
                [('company_id', '=', company.id)])
            if not comptes:
                continue
            try:
                with self.env.cr.savepoint():
                    plan = self.with_company(company)._plan_courant(company)
                    deja = self.sudo().search_count([
                        ('company_id', '=', company.id),
                        ('state', '=', 'fige'),
                        ('date_debut', '=', plan.date_debut),
                        ('type_gel', '=', 'lundi'),
                    ])
                    fige = False if deja else plan._copier_fige('lundi', _(
                        "Version du lundi %(date)s 08:00",
                        date=plan.date_debut.strftime('%d/%m/%Y')))
            except Exception:
                _logger.exception("Plan de tresorerie : gel du lundi en "
                                  "echec pour %s", company.name)
                continue
            if not fige:
                continue
            self._etape_cron_terminee()
            try:
                with self.env.cr.savepoint():
                    plan._apres_gel_lundi(fige)
            except Exception:
                _logger.exception("Plan de tresorerie : synthese ou analyse "
                                  "du lundi en echec pour %s", company.name)
            self._etape_cron_terminee()

    def action_enregistrer_note(self, texte):
        """Note de la semaine du RAF (tableau de bord)."""
        self.ensure_one()
        if not a_le_role(self.env, GROUPE_RAF, self.company_id):
            raise UserError(_("Seuls le RAF et la direction redigent la "
                              "note de la semaine."))
        if self.state != 'courant':
            raise UserError(_("Une version figee ne se modifie pas."))
        texte = (texte or '').strip()
        self.sudo().write({
            'note_semaine': texte or False,
            'note_semaine_du': self.date_debut if texte else False,
            'note_par_id': self.env.user.id if texte else False,
        })
        return True

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------
    @api.model
    def action_ouvrir_arbitrage(self):
        """Menu « Arbitrage » : decaissements a venir du plan courant."""
        company = self.env.company
        if a_le_role(self.env, GROUPE_RAF, company):
            plan = self._plan_courant(company)
        else:
            plan = self.search([('company_id', '=', company.id),
                                ('state', '=', 'courant')], limit=1)
            if not plan:
                raise UserError(_(
                    "Le plan n'a pas encore ete calcule pour cette "
                    "societe."))
        vue_liste = self.env.ref('plan_tresorerie.tresorerie_flux_view_list_arbitrage')
        return {
            'type': 'ir.actions.act_window',
            'name': _("Arbitrage des paiements"),
            'res_model': 'tresorerie.flux',
            'view_mode': 'list,form',
            'views': [(vue_liste.id, 'list'), (False, 'form')],
            'domain': [('plan_id', '=', plan.id), ('sens', '=', 'sortie'),
                       ('etat', '!=', 'realise')],
            'context': {'search_default_groupby_priorite': 1,
                        'tresorerie_plan_id': plan.id},
            'help': _("<p>Aucun decaissement a venir dans le plan.</p>"),
        }

    def action_voir_flux(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Flux - %s", self.name),
            'res_model': 'tresorerie.flux',
            'view_mode': 'pivot,list,graph,form',
            'domain': [('plan_id', '=', self.id)],
            'context': {'search_default_groupby_rubrique': 1},
        }

    def action_voir_graphique(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Courbe du solde - %s", self.name),
            'res_model': 'tresorerie.plan.periode',
            'view_mode': 'graph,list',
            'domain': [('plan_id', '=', self.id), ('type', '=', 'semaine')],
            'context': {'graph_mode': 'line'},
        }

    def action_voir_anomalies(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Donnees manquantes et alertes"),
            'res_model': 'tresorerie.anomalie',
            'view_mode': 'list,form',
            # Le tableau de bord ouvre cette action lui-meme : sans « views »
            # le client web plante (seuls les boutons de vue les completent).
            'views': [(False, 'list'), (False, 'form')],
            'domain': [('plan_id', '=', self.id)],
        }


class _LigneDePlan(models.AbstractModel):
    """Comportement commun aux lignes d'un plan : immuables une fois le plan
    fige, copiables a l'identique."""
    _name = 'tresorerie.ligne.plan.mixin'
    _description = "Ligne de plan de tresorerie"

    def _verifier_modifiable(self):
        if self.env.context.get('tresorerie_creation_fige'):
            return
        if self.filtered(lambda l: l.plan_id.state == 'fige'):
            raise UserError(_(
                "Les lignes d'une version figee ne se modifient pas."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get('tresorerie_creation_fige'):
            plans = self.env['tresorerie.plan'].browse(
                {v.get('plan_id') for v in vals_list if v.get('plan_id')})
            if plans.filtered(lambda p: p.state == 'fige'):
                raise UserError(_(
                    "On n'ajoute pas de ligne a une version figee."))
        return super().create(vals_list)

    def write(self, vals):
        self._verifier_modifiable()
        return super().write(vals)

    def unlink(self):
        self._verifier_modifiable()
        return super().unlink()

    @api.model
    def _valeurs_copie(self, lignes):
        champs = [nom for nom, champ in self._fields.items()
                  if champ.store and not champ.compute and not champ.related
                  and nom not in COLONNES_TECHNIQUES]
        resultat = []
        for ligne in lignes:
            vals = {}
            for nom in champs:
                valeur = ligne[nom]
                champ = self._fields[nom]
                if champ.type == 'many2one':
                    valeur = valeur.id
                elif champ.type in ('one2many', 'many2many'):
                    continue
                elif champ.type == 'reference':
                    valeur = '%s,%s' % (valeur._name, valeur.id) \
                        if valeur else False
                vals[nom] = valeur
            resultat.append(vals)
        return resultat


class TresorerieFlux(models.Model):
    """Ligne du plan : un montant, une date, une rubrique, une priorite, un
    etat (prevu / engage / realise) et la piece qui le justifie."""
    _name = 'tresorerie.flux'
    _description = "Flux du plan de tresorerie"
    _inherit = ['tresorerie.ligne.plan.mixin']
    _order = 'date, sens desc, rubrique_id, id'

    plan_id = fields.Many2one('tresorerie.plan', string="Plan",
                              required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='plan_id.company_id', store=True)
    currency_id = fields.Many2one(related='plan_id.currency_id')
    date = fields.Date(string="Date", required=True, index=True)
    date_valeur = fields.Date(
        string="Date de valeur",
        help="Arrivee prevue des fonds sur le compte (delai de remise, de "
             "reglement des cartes, de transfert Mobile Money).")
    semaine = fields.Date(string="Semaine du", required=True, index=True,
                          help="Lundi de la semaine du flux.")
    jour_detaille = fields.Boolean(string="Semaines 1-2")
    sens = fields.Selection([('entree', "Encaissement"),
                             ('sortie', "Decaissement")],
                            string="Sens", required=True)
    montant = fields.Monetary(
        string="Montant", required=True,
        help="Positif pour un encaissement, negatif pour un decaissement.")
    encaissement = fields.Monetary(string="Encaissements")
    decaissement = fields.Monetary(string="Decaissements")
    rubrique_id = fields.Many2one('tresorerie.rubrique', string="Rubrique",
                                  required=True, index=True)
    priorite = fields.Selection(PRIORITES, string="Priorite")
    etat = fields.Selection(ETATS_FLUX, string="Etat", required=True)
    compte_id = fields.Many2one('tresorerie.compte', string="Compte",
                                ondelete='restrict')
    partner_id = fields.Many2one('res.partner', string="Tiers",
                                 ondelete='restrict')
    libelle = fields.Char(string="Libelle")
    source_ref = fields.Reference(selection='_selection_source',
                                  string="Piece", index='btree_not_null')
    hypothese = fields.Text(string="Hypothese")
    date_echeance = fields.Date(string="Echeance initiale")
    en_retard = fields.Boolean(string="Arriere",
                               help="Echeance depassee, ramenee a "
                                    "aujourd'hui (semaine 1).")
    dans_solde = fields.Boolean(
        string="Deja dans le solde",
        help="Mouvement comptabilise au plus tard le jour du calcul : il est "
             "deja compris dans la tresorerie de l'instant.")
    # --- Arbitrage (lu sur la piece au moment de l'affichage) ------------
    reportable = fields.Boolean(string="Reportable",
                                compute='_compute_arbitrage')
    date_proposee = fields.Date(string="Date proposee",
                                compute='_compute_arbitrage')
    statut_report = fields.Selection(
        [('aucun', "Aucun"), ('propose', "A valider"),
         ('valide', "Valide")], string="Report",
        compute='_compute_arbitrage')

    def _sources_reportables(self):
        """{flux.id: piece reportable ou False}, resolu par lots : une
        verification d'existence et une lecture par modele, pas par flux."""
        resultat = dict.fromkeys(self.ids, False)
        par_modele = {}
        for flux_id, ref in refs_des_flux(self).items():
            modele, ident = ref.split(',')
            if modele in MODELES_REPORTABLES:
                par_modele.setdefault(modele, []).append(
                    (flux_id, int(ident)))
        champs = {
            'account.move': ['move_type', 'state', 'payment_state',
                             'tresorerie_date_proposee',
                             'tresorerie_report_valide', 'tresorerie_litige'],
            'purchase.order': ['tresorerie_date_proposee',
                               'tresorerie_report_valide'],
        }
        for modele, couples in par_modele.items():
            existantes = self.env[modele].browse(
                list({ident for __, ident in couples})).exists()
            existantes.fetch(champs[modele])
            par_id = {piece.id: piece for piece in existantes}
            for flux_id, ident in couples:
                piece = par_id.get(ident)
                if piece and modele == 'account.move' and \
                        piece.move_type not in ('in_invoice', 'in_receipt'):
                    piece = False
                resultat[flux_id] = piece or False
        return resultat

    def _source_reportable(self):
        self.ensure_one()
        return self._sources_reportables()[self.id]

    def _compute_arbitrage(self):
        # En sudo : l'acces au plan suffit pour voir l'etat d'un report, un
        # lecteur (commissaire aux comptes) n'a pas toujours acces aux
        # factures.
        sources = self.filtered(
            lambda f: f.sens == 'sortie').sudo()._sources_reportables()
        for flux in self:
            source = sources.get(flux.id, False)
            flux.reportable = bool(source)
            proposee = source.tresorerie_date_proposee if source else False
            flux.date_proposee = proposee
            if not proposee or (flux.date_echeance
                                and proposee <= flux.date_echeance):
                flux.statut_report = 'aucun' if not proposee else 'valide'
            else:
                flux.statut_report = 'valide' \
                    if source.tresorerie_report_valide else 'propose'

    def _pieces_reportables(self):
        """Pieces (factures, commandes) derriere ces flux, sans doublon."""
        pieces = []
        sources = self._sources_reportables()
        for flux in self:
            source = sources[flux.id]
            if source and source not in pieces:
                pieces.append(source)
        return pieces

    def action_proposer_report(self):
        if not a_le_role(self.env, GROUPE_RAF, self.company_id):
            raise UserError(_("Seuls le RAF et la direction proposent un "
                              "report."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Proposer un report"),
            'res_model': 'tresorerie.report.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'tresorerie_flux_ids': self.ids},
        }

    def action_assistant_arbitrage(self):
        """Bouton de la liste d'arbitrage (sans selection necessaire)."""
        plan = self.plan_id[:1] or self.env['tresorerie.plan'].browse(
            self.env.context.get('tresorerie_plan_id')).exists()
        return self.env['tresorerie.report.wizard'].action_assistant(
            plan or None)

    def action_valider_reports(self):
        """Direction (ou delegue) : valide les reports proposes."""
        if not all(est_valideur(self.env, company=c)
                   for c in self.company_id or self.env.company):
            raise UserError(_("Seule la direction (ou son delegue) valide un "
                              "report."))
        pieces = [p for p in self._pieces_reportables()
                  if p.tresorerie_date_proposee
                  and not p.tresorerie_report_valide]
        if not pieces:
            raise UserError(_("Aucun report a valider dans la selection."))
        for piece in pieces:
            piece.write({'tresorerie_report_valide': True})
        return self._apres_arbitrage(_("%s report(s) valide(s).",
                                       len(pieces)))

    def action_retirer_report(self):
        if not a_le_role(self.env, GROUPE_RAF, self.company_id):
            raise UserError(_("Seuls le RAF et la direction retirent un "
                              "report."))
        pieces = [p for p in self._pieces_reportables()
                  if p.tresorerie_date_proposee]
        if not pieces:
            raise UserError(_("Aucune date proposee dans la selection."))
        for piece in pieces:
            piece.write({'tresorerie_date_proposee': False})
        return self._apres_arbitrage(_("%s date(s) proposee(s) retiree(s).",
                                       len(pieces)))

    def _apres_arbitrage(self, message):
        """Recalcule le plan courant et previent l'utilisateur."""
        plans = self.plan_id.filtered(lambda p: p.state == 'courant')
        plans.sudo()._calculer()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': message,
                'next': {'type': 'ir.actions.client', 'tag': 'reload'},
            },
        }

    @api.model
    def _selection_source(self):
        candidats = [
            ('account.move', "Piece comptable"),
            ('account.payment', "Paiement"),
            ('purchase.order', "Commande fournisseur"),
            ('avance.achat', "Demande d'achat direct"),
            ('tresorerie.recurrent', "Depense recurrente"),
            ('tresorerie.achat.famille', "Achats courants"),
            ('tresorerie.saisie', "Saisie exceptionnelle"),
            ('pos.session', "Session de caisse"),
            ('pos.payment.method', "Moyen de paiement"),
        ]
        return [(m, n) for m, n in candidats if m in self.env]

    def action_ouvrir_source(self):
        self.ensure_one()
        if not self.source_ref or not self.source_ref.exists():
            raise UserError(_("La piece source n'existe plus."))
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.source_ref._name,
            'res_id': self.source_ref.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
        }


class TresoreriePlanPeriode(models.Model):
    """Ligne du tableau : une semaine (13) ou un jour (14)."""
    _name = 'tresorerie.plan.periode'
    _description = "Periode du plan de tresorerie"
    _inherit = ['tresorerie.ligne.plan.mixin']
    _order = 'type desc, date_debut'

    plan_id = fields.Many2one('tresorerie.plan', string="Plan",
                              required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='plan_id.company_id', store=True)
    currency_id = fields.Many2one(related='plan_id.currency_id')
    type = fields.Selection([('semaine', "Semaine"), ('jour', "Jour"),
                             ('mois', "Mois")],
                            string="Type", required=True)
    libelle = fields.Char(string="Periode")
    date_debut = fields.Date(string="Du", required=True)
    date_fin = fields.Date(string="Au", required=True)
    statut_jour = fields.Selection(STATUTS_JOUR, string="Statut")
    solde_initial = fields.Monetary(string="Solde initial")
    encaissements = fields.Monetary(string="Encaissements")
    decaissements = fields.Monetary(string="Decaissements")
    decaissements_p1 = fields.Monetary(string="dont P1")
    decaissements_p2 = fields.Monetary(string="dont P2")
    decaissements_p3 = fields.Monetary(string="dont P3")
    solde_final = fields.Monetary(string="Solde final")
    seuil = fields.Monetary(string="Seuil")
    marge = fields.Monetary(string="Marge disponible",
                            help="Solde final - seuil d'alerte.")
    capacite = fields.Monetary(
        string="Capacite", help="Solde final + lignes de credit confirmees "
                                "en vigueur.")
    alerte = fields.Boolean(string="Alerte")
    alerte_motif = fields.Char(string="Motif")

    @api.depends('libelle')
    def _compute_display_name(self):
        for periode in self:
            periode.display_name = periode.libelle


class TresoreriePlanCompte(models.Model):
    """Soldes d'un compte au moment du calcul (conserves dans l'historique)."""
    _name = 'tresorerie.plan.compte'
    _description = "Solde d'un compte dans le plan"
    _inherit = ['tresorerie.ligne.plan.mixin']
    _order = 'sequence, id'

    plan_id = fields.Many2one('tresorerie.plan', string="Plan",
                              required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='plan_id.company_id', store=True)
    currency_id = fields.Many2one(related='plan_id.currency_id')
    sequence = fields.Integer()
    compte_id = fields.Many2one('tresorerie.compte', string="Compte",
                                ondelete='restrict')
    name = fields.Char(string="Libelle")
    type = fields.Selection(TYPES_COMPTE, string="Type")
    inclure_total = fields.Boolean(string="Dans le total")
    solde_rapproche = fields.Monetary(string="Solde comptable")
    emis_en_attente = fields.Monetary(string="Emis non debites")
    disponible = fields.Monetary(string="Disponible")
    en_transit = fields.Monetary(string="En transit")
    transit_ancien = fields.Monetary(string="Transit ancien (non retenu)")
    plafond = fields.Monetary(string="Plafond")
    utilise = fields.Monetary(string="Utilise")
    reliquat = fields.Monetary(string="Reliquat")
    capacite = fields.Monetary(string="Capacite")
    validite_credit = fields.Char(string="Validite")
    dernier_releve_date = fields.Date(string="Dernier releve")
    dernier_releve_solde = fields.Monetary(string="Solde du releve")
    nb_non_rapprochees = fields.Integer(string="Non rapprochees")
    nb_cheques_anciens = fields.Integer(string="Emis anciens")
    fiabilite = fields.Selection(FIABILITE, string="Fiabilite")
    fiabilite_motif = fields.Char(string="Motif")


class TresorerieAnomalie(models.Model):
    """Donnee manquante, reliquat a apurer ou alerte de tension."""
    _name = 'tresorerie.anomalie'
    _description = "Anomalie du plan de tresorerie"
    _inherit = ['tresorerie.ligne.plan.mixin']
    _order = 'sequence, id'

    plan_id = fields.Many2one('tresorerie.plan', string="Plan",
                              required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='plan_id.company_id', store=True)
    currency_id = fields.Many2one(related='plan_id.currency_id')
    sequence = fields.Integer()
    gravite = fields.Selection(GRAVITES, string="Gravite", required=True,
                               default='attention')
    categorie = fields.Selection(CATEGORIES_ANOMALIE, string="Categorie",
                                 required=True)
    message = fields.Text(string="Message", required=True)
    montant = fields.Monetary(string="Montant")
    date = fields.Date(string="Date")
    compte_id = fields.Many2one('tresorerie.compte', string="Compte",
                                ondelete='restrict')
    source_ref = fields.Reference(selection='_selection_source',
                                  string="Piece")

    @api.model
    def _selection_source(self):
        return self.env['tresorerie.flux']._selection_source() + [
            ('tresorerie.compte', "Compte de tresorerie"),
            ('res.partner', "Partenaire"),
            ('account.account', "Compte comptable"),
            ('tresorerie.config', "Parametres"),
        ]

    def action_ouvrir_source(self):
        self.ensure_one()
        if not self.source_ref or not self.source_ref.exists():
            raise UserError(_("Aucune piece rattachee."))
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.source_ref._name,
            'res_id': self.source_ref.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }
