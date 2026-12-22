# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .tresorerie_config import GROUPE_DIRECTION, a_le_role

TYPES_COMPTE = [
    ('banque', "Banque"),
    ('mobile_money', "Mobile Money"),
    ('caisse', "Caisse"),
    ('reserve', "Reserve de monnaie"),
    ('mandat', "Fonds confies (mandat)"),
    ('transit', "Virements de fonds en transit"),
]

FIABILITE = [
    ('ok', "Solde confirme"),
    ('non_rapproche', "Lignes non rapprochees"),
    ('releve_ancien', "Releve trop ancien"),
    ('aucun_releve', "Aucun releve"),
    ('sans_objet', "Sans objet"),
]

# Types dont le solde se confirme par un releve externe.
TYPES_RELEVE = ('banque', 'mobile_money', 'mandat')


class TresorerieCompte(models.Model):
    """Compte suivi par le plan : un compte de liquidite (5x) et les comptes
    de paiements en attente des journaux qui l'alimentent."""
    _name = 'tresorerie.compte'
    _description = "Compte de tresorerie"
    _inherit = ['tresorerie.societe.mixin']
    _order = 'sequence, id'
    _check_company_auto = True

    name = fields.Char(string="Compte", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string="Societe", required=True, index=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    type = fields.Selection(TYPES_COMPTE, string="Type", required=True,
                            default='banque')
    account_id = fields.Many2one(
        'account.account', string="Compte comptable", required=True,
        check_company=True,
        help="Compte de liquidite (banque, caisse, mobile money). Pour un "
             "compte de virements de fonds (585), seules les sommes non "
             "encore arrivees (non lettrees) sont retenues.")
    journal_ids = fields.Many2many(
        'account.journal', 'tresorerie_compte_journal_rel', 'compte_id',
        'journal_id', string="Journaux", check_company=True,
        domain="[('type', 'in', ('bank', 'cash', 'credit'))]",
        help="Journaux qui mouvementent ce compte : leurs releves servent a "
             "dater le dernier releve et a compter les lignes non "
             "rapprochees.")
    compte_attente_ids = fields.Many2many(
        'account.account', 'tresorerie_compte_attente_rel', 'compte_id',
        'account_id', string="Comptes de paiements en attente",
        check_company=True,
        help="Comptes ou Odoo loge les paiements emis ou recus tant qu'ils "
             "ne sont pas rapproches avec le releve. Un cheque emis y reste "
             "jusqu'a son debit : il est deduit du disponible des son "
             "emission, et une seule fois.")
    inclure_total = fields.Boolean(
        string="Compte dans la tresorerie totale", default=True)
    solde_minimum = fields.Monetary(
        string="Solde minimum",
        help="Disponible en dessous duquel le compte est signale (encaisse "
             "de securite d'une caisse, minimum exige par la banque).")
    delai_encaissement = fields.Integer(
        string="Delai d'arrivee des fonds (jours)",
        help="Delai entre la vente et l'arrivee des fonds sur ce compte "
             "(remise des especes, reglement des cartes, transfert Mobile "
             "Money). Sert a la date de valeur des encaissements prevus.")
    ligne_credit_ids = fields.One2many(
        'tresorerie.ligne.credit', 'compte_id',
        string="Lignes de credit et decouverts")
    note = fields.Text(string="Notes")

    # --- Soldes (calcules a la volee) ------------------------------------
    solde_rapproche = fields.Monetary(
        string="Solde comptable", compute='_compute_soldes',
        help="Mouvements passes sur le compte de liquidite (releves "
             "importes, especes).")
    emis_en_attente = fields.Monetary(
        string="Emis non debites", compute='_compute_soldes',
        help="Cheques et virements emis, comptabilises, pas encore "
             "debites (montant negatif).")
    disponible = fields.Monetary(string="Disponible",
                                 compute='_compute_soldes')
    en_transit = fields.Monetary(
        string="Fonds en transit", compute='_compute_soldes',
        help="Encaissements comptabilises pas encore arrives sur le compte, "
             "de moins du delai parametre.")
    transit_ancien = fields.Monetary(
        string="Transit ancien non retenu", compute='_compute_soldes')
    plafond = fields.Monetary(string="Plafond confirme",
                              compute='_compute_soldes')
    utilise = fields.Monetary(string="Part utilisee",
                              compute='_compute_soldes')
    reliquat = fields.Monetary(string="Reliquat", compute='_compute_soldes')
    capacite = fields.Monetary(string="Capacite de paiement",
                               compute='_compute_soldes')
    validite_credit = fields.Char(string="Validite",
                                  compute='_compute_soldes')
    dernier_releve_date = fields.Date(string="Dernier releve",
                                      compute='_compute_soldes')
    dernier_releve_solde = fields.Monetary(string="Solde du releve",
                                           compute='_compute_soldes')
    nb_non_rapprochees = fields.Integer(string="Lignes non rapprochees",
                                        compute='_compute_soldes')
    nb_cheques_anciens = fields.Integer(
        string="Emis en attente depuis longtemps", compute='_compute_soldes')
    fiabilite = fields.Selection(FIABILITE, string="Fiabilite",
                                 compute='_compute_soldes')
    fiabilite_motif = fields.Char(string="Motif", compute='_compute_soldes')

    _compte_unique = models.Constraint(
        'UNIQUE(account_id, company_id)',
        "Ce compte comptable est deja suivi par un autre compte de "
        "tresorerie.")

    @api.constrains('account_id', 'compte_attente_ids', 'company_id')
    def _check_comptes_partages(self):
        """Un compte d'attente partage entre deux comptes de tresorerie
        serait compte deux fois dans la tresorerie totale."""
        for compte in self:
            autres = self.search([('company_id', '=', compte.company_id.id),
                                  ('id', '!=', compte.id)])
            deja = autres.account_id | autres.compte_attente_ids
            communs = (compte.account_id | compte.compte_attente_ids) & deja
            if communs:
                raise ValidationError(_(
                    "%(comptes)s est deja rattache a un autre compte de "
                    "tresorerie : il serait compte deux fois.",
                    comptes=", ".join(communs.mapped('display_name'))))
            if compte.account_id in compte.compte_attente_ids:
                raise ValidationError(_(
                    "Le compte comptable ne peut pas etre aussi un compte "
                    "d'attente du meme compte de tresorerie."))
            non_lettrables = compte.compte_attente_ids.filtered(
                lambda a: not a.reconcile)
            if non_lettrables:
                raise ValidationError(_(
                    "%(comptes)s n'est pas lettrable : ses montants en attente "
                    "ne peuvent pas etre suivis. Le rendre lettrable ou le "
                    "retirer des comptes d'attente.",
                    comptes=", ".join(non_lettrables.mapped('display_name'))))

    # ------------------------------------------------------------------
    # Soldes
    # ------------------------------------------------------------------
    def _compute_soldes(self):
        # Calcul en sudo : un lecteur du plan n'a pas forcement acces aux
        # journaux ni aux ecritures ; il ne voit que ses comptes autorises.
        etats = self.sudo()._calculer_etats()
        for compte in self:
            etat = etats.get(compte.id, {})
            for champ in ('solde_rapproche', 'emis_en_attente', 'disponible',
                          'en_transit', 'transit_ancien', 'plafond',
                          'utilise', 'reliquat', 'capacite'):
                compte[champ] = etat.get(champ, 0.0)
            compte.validite_credit = etat.get('validite_credit') or False
            compte.dernier_releve_date = etat.get('dernier_releve_date')
            compte.dernier_releve_solde = etat.get('dernier_releve_solde',
                                                   0.0)
            compte.nb_non_rapprochees = etat.get('nb_non_rapprochees', 0)
            compte.nb_cheques_anciens = etat.get('nb_cheques_anciens', 0)
            compte.fiabilite = etat.get('fiabilite') or 'sans_objet'
            compte.fiabilite_motif = etat.get('fiabilite_motif') or False

    def _montant_societe(self, ligne_balance, ligne_devise, account, config):
        """Montant en devise societe ; un compte tenu en euros est converti
        au taux fixe parametre (655,957 par defaut)."""
        company_currency = self.company_id.currency_id
        if account.currency_id and account.currency_id != company_currency \
                and account.currency_id.name == 'EUR':
            return ligne_devise * config.taux_eur
        return ligne_balance

    def _calculer_etats(self, date_ref=None):
        """Etat de chaque compte au ``date_ref`` (aujourd'hui par defaut).

        Retourne ``{compte.id: {...}}``. Lit les ecritures comptabilisees :

        * solde du compte de liquidite (sauf compte de transit) ;
        * elements non lettres des comptes d'attente : les montants
          negatifs (emis non debites) sont toujours deduits ; les montants
          positifs (fonds en transit) ne sont retenus que s'ils ont moins de
          ``jours_transit_max`` jours.
        """
        resultat = {}
        if not self:
            return resultat
        forcee = self.env.context.get('tresorerie_aujourdhui')
        date_ref = date_ref or (fields.Date.to_date(forcee) if forcee
                                else fields.Date.context_today(self))
        AML = self.env['account.move.line'].sudo()
        for company in self.company_id:
            comptes = self.filtered(lambda c: c.company_id == company)
            config = self.env['tresorerie.config']._pour_societe(company)
            limite_transit = date_ref - timedelta(days=config.jours_transit_max)
            limite_cheque = date_ref - timedelta(days=config.jours_cheque_max)
            limite_releve = date_ref - timedelta(days=config.jours_releve_max)

            # Soldes des comptes de liquidite.
            liquidites = comptes.filtered(lambda c: c.type != 'transit')
            soldes = {}
            if liquidites:
                for account, balance, devise in AML._read_group(
                        [('account_id', 'in', liquidites.account_id.ids),
                         ('parent_state', '=', 'posted'),
                         ('date', '<=', date_ref),
                         ('company_id', '=', company.id)],
                        ['account_id'],
                        ['balance:sum', 'amount_currency:sum']):
                    soldes[account.id] = comptes[:1]._montant_societe(
                        balance, devise, account, config)

            # Elements non lettres des comptes d'attente (et des comptes de
            # transit, qui fonctionnent pareil s'ils sont lettrables).
            transits = comptes.filtered(lambda c: c.type == 'transit')
            comptes_ouverts = comptes.compte_attente_ids | \
                transits.account_id.filtered('reconcile')
            # Transit non lettrable : seul son solde a un sens, sans date.
            soldes_transit = {}
            non_lettrables = transits.account_id.filtered(
                lambda a: not a.reconcile)
            if non_lettrables:
                for account, balance in AML._read_group(
                        [('account_id', 'in', non_lettrables.ids),
                         ('parent_state', '=', 'posted'),
                         ('date', '<=', date_ref),
                         ('company_id', '=', company.id)],
                        ['account_id'], ['balance:sum']):
                    soldes_transit[account.id] = balance
            # « Au » date_ref : un cheque debite et lettre depuis etait
            # encore en attente ce jour-la.
            ouverts = AML.browse()
            if comptes_ouverts:
                ouverts = AML.search([
                    ('account_id', 'in', comptes_ouverts.ids),
                    ('parent_state', '=', 'posted'),
                    ('date', '<=', date_ref),
                    ('company_id', '=', company.id),
                    '|', ('reconciled', '=', False),
                    '|', ('matched_debit_ids.max_date', '>', date_ref),
                    ('matched_credit_ids.max_date', '>', date_ref),
                ])

            for compte in comptes:
                etat = {
                    'solde_rapproche': 0.0, 'emis_en_attente': 0.0,
                    'en_transit': 0.0, 'transit_ancien': 0.0,
                    'nb_cheques_anciens': 0,
                }
                if compte.type != 'transit':
                    etat['solde_rapproche'] = soldes.get(
                        compte.account_id.id, 0.0)
                comptes_compte = compte.compte_attente_ids
                if compte.type == 'transit':
                    comptes_compte |= compte.account_id
                    solde = soldes_transit.get(compte.account_id.id, 0.0)
                    if solde < 0:
                        etat['emis_en_attente'] += solde
                    else:
                        etat['transit_ancien'] += solde
                for ligne in ouverts.filtered(
                        lambda l: l.account_id in comptes_compte):
                    montant = ligne.amount_residual + sum(
                        p.amount for p in ligne.matched_credit_ids
                        if p.max_date > date_ref) - sum(
                        p.amount for p in ligne.matched_debit_ids
                        if p.max_date > date_ref)
                    if montant < 0:
                        etat['emis_en_attente'] += montant
                        if ligne.date < limite_cheque:
                            etat['nb_cheques_anciens'] += 1
                    elif ligne.date >= limite_transit:
                        etat['en_transit'] += montant
                    else:
                        etat['transit_ancien'] += montant
                etat['disponible'] = (etat['solde_rapproche']
                                      + etat['emis_en_attente'])

                # Lignes de credit confirmees et en vigueur.
                lignes = compte.ligne_credit_ids.filtered(
                    lambda l: l._en_vigueur(date_ref))
                plafond = sum(lignes.mapped('plafond'))
                utilise = max(0.0, -etat['disponible'])
                etat.update({
                    'plafond': plafond,
                    'utilise': min(utilise, plafond) if plafond else 0.0,
                    'reliquat': max(0.0, plafond - utilise),
                    # Si le disponible est negatif, la part utilisee y est
                    # deja : capacite = reliquat, sans la deduire deux fois.
                    'capacite': etat['disponible'] + plafond,
                    'validite_credit': ", ".join(
                        "%s -> %s" % (
                            fields.Date.to_string(l.date_debut) or '...',
                            fields.Date.to_string(l.date_fin) or '...')
                        for l in lignes) or False,
                })
                etat.update(compte._etat_releve(limite_releve))
                resultat[compte.id] = etat
        return resultat

    def _etat_releve(self, limite_releve):
        """Date et solde du dernier releve, lignes non rapprochees."""
        self.ensure_one()
        if self.type not in TYPES_RELEVE or not self.journal_ids:
            return {'fiabilite': 'sans_objet', 'fiabilite_motif': False,
                    'dernier_releve_date': False, 'dernier_releve_solde': 0.0,
                    'nb_non_rapprochees': 0}
        Releve = self.env['account.bank.statement'].sudo()
        Ligne = self.env['account.bank.statement.line'].sudo()
        releve = Releve.search([('journal_id', 'in', self.journal_ids.ids)],
                               order='date desc, id desc', limit=1)
        derniere_ligne = Ligne.search(
            [('journal_id', 'in', self.journal_ids.ids),
             ('state', '=', 'posted')], order='date desc, id desc', limit=1)
        date_releve = max(filter(None, [releve.date, derniere_ligne.date]),
                          default=False)
        non_rapprochees = Ligne.search_count([
            ('journal_id', 'in', self.journal_ids.ids),
            ('state', '=', 'posted'),
            ('is_reconciled', '=', False),
        ])
        if not date_releve:
            fiabilite, motif = 'aucun_releve', _(
                "Aucun releve importe : le solde du jour ne peut pas etre "
                "confirme.")
        elif date_releve < limite_releve:
            fiabilite, motif = 'releve_ancien', _(
                "Dernier releve au %(date)s : le solde du jour ne peut pas "
                "etre confirme.", date=fields.Date.to_string(date_releve))
        elif non_rapprochees:
            fiabilite, motif = 'non_rapproche', _(
                "%(nb)s ligne(s) de releve non rapprochee(s).",
                nb=non_rapprochees)
        else:
            fiabilite, motif = 'ok', False
        return {
            'fiabilite': fiabilite,
            'fiabilite_motif': motif,
            'dernier_releve_date': date_releve,
            'dernier_releve_solde': releve.balance_end_real if releve else 0.0,
            'nb_non_rapprochees': non_rapprochees,
        }

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------
    def action_detecter_attente(self):
        """Reprend les comptes de paiements en attente des journaux."""
        for compte in self:
            lignes = compte.journal_ids.inbound_payment_method_line_ids \
                | compte.journal_ids.outbound_payment_method_line_ids
            comptes = lignes.payment_account_id
            if 'pos.payment.method' in self.env:
                # Les paiements du point de vente par banque ou mobile money
                # attendent sur le compte du moyen de paiement.
                comptes |= self.env['pos.payment.method'].sudo().search([
                    ('journal_id', 'in', compte.journal_ids.ids),
                ]).outstanding_account_id
            comptes = comptes.filtered(
                lambda a: a != compte.account_id and a.reconcile)
            autres = self.search([('company_id', '=', compte.company_id.id),
                                  ('id', '!=', compte.id)])
            comptes -= autres.account_id | autres.compte_attente_ids
            compte.compte_attente_ids = [(6, 0, comptes.ids)]
        return True

    @api.model
    def action_initialiser(self):
        """Cree un compte de tresorerie par compte de liquidite des journaux
        de banque et de caisse de la societe courante, sans doublon."""
        company = self.env.company
        existants = self.search([('company_id', '=', company.id)])
        deja = existants.account_id | existants.compte_attente_ids
        journaux = self.env['account.journal'].search([
            ('company_id', '=', company.id),
            ('type', 'in', ('bank', 'cash')),
        ])
        crees = self.browse()
        par_compte = {}
        for journal in journaux:
            account = journal.default_account_id
            if not account or account in deja:
                continue
            if account.account_type != 'asset_cash' and \
                    not account.code.startswith('473'):
                # Ex. journal « Acomptes clients » sur 419 : pas de la
                # tresorerie.
                continue
            par_compte.setdefault(account, self.env['account.journal'])
            par_compte[account] |= journal
        for account, journals in par_compte.items():
            crees |= self.create({
                'name': journals[:1].name,
                'company_id': company.id,
                'account_id': account.id,
                'journal_ids': [(6, 0, journals.ids)],
                'type': self._deviner_type(account, journals),
            })
        crees.action_detecter_attente()
        transfert = company.transfer_account_id
        if transfert and transfert not in (deja | crees.account_id
                                           | crees.compte_attente_ids):
            crees |= self.create({
                'name': _("Virements de fonds en transit"),
                'company_id': company.id,
                'account_id': transfert.id,
                'type': 'transit',
                'inclure_total': bool(transfert.reconcile),
            })
        return {
            'type': 'ir.actions.act_window',
            'name': _("Comptes de tresorerie"),
            'res_model': 'tresorerie.compte',
            'view_mode': 'list,form',
            'domain': [('company_id', '=', company.id)],
        }

    @api.model
    def _deviner_type(self, account, journals):
        code = account.code or ''
        noms = ' '.join(journals.mapped('name')).lower()
        if code.startswith('473'):
            return 'mandat'
        if code.startswith('55') or 'momo' in noms or 'mobile' in noms \
                or 'moov' in noms or 'electronique' in noms:
            return 'mobile_money'
        if code.startswith('5711') and ('reserve' in noms or 'fonds' in noms):
            return 'reserve'
        if code.startswith('57') or all(j.type == 'cash' for j in journals):
            return 'caisse'
        return 'banque'


class TresorerieLigneCredit(models.Model):
    """Decouvert autorise ou ligne de credit d'un compte bancaire.

    Une demande reste en simulation jusqu'a sa confirmation par la direction
    et sa prise d'effet. Elle n'engendre jamais d'encaissement : elle ne
    joue que sur la capacite de paiement.
    """
    _name = 'tresorerie.ligne.credit'
    _description = "Ligne de credit / decouvert"
    _inherit = ['tresorerie.societe.mixin', 'mail.thread']
    _order = 'date_debut desc, id desc'

    compte_id = fields.Many2one('tresorerie.compte', string="Compte",
                                required=True, ondelete='cascade',
                                index=True)
    company_id = fields.Many2one(related='compte_id.company_id', store=True)
    currency_id = fields.Many2one(related='compte_id.currency_id')
    name = fields.Char(string="Libelle", required=True, tracking=True)
    type = fields.Selection(
        [('decouvert', "Decouvert autorise"),
         ('ligne', "Ligne de credit confirmee"),
         ('facilite', "Facilite de caisse")],
        string="Type", required=True, default='decouvert', tracking=True)
    plafond = fields.Monetary(string="Plafond", required=True,
                              tracking=True)
    date_debut = fields.Date(string="Prise d'effet", tracking=True)
    date_fin = fields.Date(string="Fin de validite", tracking=True)
    state = fields.Selection(
        [('simulation', "Demande / simulation"),
         ('confirmee', "Confirmee")],
        string="Etat", default='simulation', required=True, tracking=True)
    confirme_par_id = fields.Many2one('res.users', string="Confirmee par",
                                      readonly=True, copy=False)
    confirme_le = fields.Datetime(string="Confirmee le", readonly=True,
                                  copy=False)
    note = fields.Text(string="Notes")

    _plafond_positif = models.Constraint(
        'CHECK (plafond >= 0)', "Le plafond ne peut pas etre negatif.")
    _dates = models.Constraint(
        'CHECK (date_fin IS NULL OR date_debut IS NULL '
        'OR date_fin >= date_debut)',
        "La fin de validite precede la prise d'effet.")

    def _en_vigueur(self, jour):
        self.ensure_one()
        return (self.state == 'confirmee'
                and (not self.date_debut or self.date_debut <= jour)
                and (not self.date_fin or self.date_fin >= jour))

    def action_confirmer(self):
        if not a_le_role(self.env, GROUPE_DIRECTION, self.company_id):
            raise UserError(_(
                "Seule la direction confirme une ligne de credit ou un "
                "decouvert."))
        for ligne in self:
            if not ligne.date_debut:
                raise UserError(_(
                    "Indiquer la date de prise d'effet avant de confirmer "
                    "« %s ».", ligne.name))
        self.write({'state': 'confirmee',
                    'confirme_par_id': self.env.user.id,
                    'confirme_le': fields.Datetime.now()})
        return True

    def action_simulation(self):
        if not a_le_role(self.env, GROUPE_DIRECTION, self.company_id):
            raise UserError(_(
                "Seule la direction modifie une ligne de credit confirmee."))
        self.write({'state': 'simulation', 'confirme_par_id': False,
                    'confirme_le': False})
        return True

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            # Une demande saisie par le RAF reste une simulation.
            for vals in vals_list:
                compte = self.env['tresorerie.compte'].browse(
                    vals.get('compte_id')
                    or self.env.context.get('default_compte_id')).sudo()
                if not a_le_role(self.env, GROUPE_DIRECTION,
                                 compte.company_id):
                    vals.update(state='simulation', confirme_par_id=False,
                                confirme_le=False)
        return super().create(vals_list)

    def write(self, vals):
        # Deplacer une ligne confirmee engage aussi la societe d'arrivee.
        societes = self.company_id | self.env['tresorerie.compte'].browse(
            vals.get('compte_id') or []).sudo().company_id
        if not self.env.su and not a_le_role(self.env, GROUPE_DIRECTION,
                                             societes):
            if self.filtered(lambda l: l.state == 'confirmee') or \
                    vals.get('state') == 'confirmee' or \
                    {'confirme_par_id', 'confirme_le'} & set(vals):
                raise UserError(_(
                    "Seule la direction modifie une ligne de credit "
                    "confirmee."))
        return super().write(vals)
