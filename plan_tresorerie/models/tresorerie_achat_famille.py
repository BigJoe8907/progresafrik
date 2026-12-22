# -*- coding: utf-8 -*-
"""Achats courants par famille (farine, beurre, gasoil, emballages...).

Une boutique rachete chaque semaine ou chaque mois a peu pres la meme chose,
bien avant qu'une facture ou une commande existe. Chaque famille porte ce
besoin habituel ; le plan n'en retient que la part qui n'est pas deja
couverte, sur la meme periode, par un achat comptabilise, une commande
confirmee ou un achat direct autorise. Le reste a prevoir n'est jamais
negatif.

La periode du besoin (quand on achete) et la date de paiement (quand on
regle) sont distinctes : le paiement tombe ``delai_paiement`` jours plus
tard."""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from ..tools import prevision as calc
from .tresorerie_rubrique import PRIORITES


class TresorerieAchatFamille(models.Model):
    _name = 'tresorerie.achat.famille'
    _description = "Famille d'achats courants"
    _inherit = ['tresorerie.societe.mixin', 'mail.thread']
    _order = 'sequence, name'
    _check_company_auto = True

    name = fields.Char(string="Famille", required=True, tracking=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True, tracking=True)
    company_id = fields.Many2one(
        'res.company', string="Societe", required=True, index=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    # --- Ce que la famille recouvre ---------------------------------------
    categ_ids = fields.Many2many(
        'product.category', 'tresorerie_achat_famille_categ_rel',
        'famille_id', 'categ_id', string="Categories d'articles",
        help="Sous-categories comprises.")
    compte_charge_ids = fields.Many2many(
        'account.account', 'tresorerie_achat_famille_compte_rel',
        'famille_id', 'account_id', string="Comptes d'achat",
        check_company=True,
        help="Pour les achats sans article (gasoil sur 605...). Une ligne "
             "de la famille porte l'une des categories OU l'un des comptes.")
    partner_ids = fields.Many2many(
        'res.partner', 'tresorerie_achat_famille_partner_rel',
        'famille_id', 'partner_id', string="Fournisseurs habituels",
        help="Sans categorie ni compte, toutes les factures de ces "
             "fournisseurs font la famille. Vide : les fournisseurs des "
             "factures passees.")
    # --- Besoin -------------------------------------------------------------
    periode = fields.Selection(
        [('semaine', "Par semaine"), ('mois', "Par mois")],
        string="Besoin", required=True, default='semaine', tracking=True)
    methode = fields.Selection(
        [('historique', "Moyenne des periodes passees"),
         ('manuel', "Montant saisi")],
        string="Estimation", required=True, default='historique',
        tracking=True,
        help="Moyenne : achats factures (TTC) des dernieres periodes "
             "completes, la plus faible et la plus forte retirees.")
    nb_periodes = fields.Integer(string="Periodes observees", default=8,
                                 required=True, tracking=True)
    montant = fields.Monetary(string="Montant par periode", tracking=True)
    besoin = fields.Monetary(string="Besoin estime par periode",
                             compute='_compute_besoin')
    besoin_detail = fields.Char(string="D'apres", compute='_compute_besoin')
    # --- Reglement ----------------------------------------------------------
    delai_paiement = fields.Integer(
        string="Delai de paiement (jours)", default=0, required=True,
        tracking=True,
        help="Jours entre l'achat (debut de la periode, ou aujourd'hui pour "
             "la periode en cours) et le paiement. 0 : au comptant.")
    rubrique_id = fields.Many2one(
        'tresorerie.rubrique', string="Rubrique", required=True,
        tracking=True, domain="[('sens', 'in', ('sortie', 'les_deux'))]",
        default=lambda self: self.env['tresorerie.rubrique'].search(
            [('code', '=', 'DEC-FRS')], limit=1),
        help="La rubrique ou tombera le paiement reel (fournisseurs), pour "
             "que l'analyse des ecarts compare la meme chose.")
    priorite = fields.Selection(PRIORITES, string="Priorite", tracking=True,
                                default='p2')
    compte_id = fields.Many2one('tresorerie.compte', string="Compte de "
                                "reglement", check_company=True)
    note = fields.Text(string="Notes")

    _nb_periodes_positif = models.Constraint(
        'CHECK (nb_periodes BETWEEN 1 AND 52)',
        "Observer entre 1 et 52 periodes.")
    _delai_positif = models.Constraint(
        'CHECK (delai_paiement >= 0)',
        "Le delai de paiement ne peut pas etre negatif.")

    @api.constrains('categ_ids', 'compte_charge_ids', 'partner_ids',
                    'methode', 'montant', 'active')
    def _check_famille(self):
        for famille in self:
            if not (famille.categ_ids or famille.compte_charge_ids
                    or famille.partner_ids):
                raise ValidationError(_(
                    "%s : indiquez au moins une categorie d'articles, un "
                    "compte d'achat ou un fournisseur.", famille.name))
            if famille.methode == 'manuel' and famille.montant <= 0:
                raise ValidationError(_(
                    "%s : indiquez le montant du besoin par periode.",
                    famille.name))
            famille._verifier_chevauchement()

    def _verifier_chevauchement(self):
        """Une meme facture ne compte ni dans deux familles, ni dans une
        famille et une depense recurrente."""
        self.ensure_one()
        if not self.active:
            return
        autres = self.sudo().search([
            ('id', '!=', self.id), ('company_id', '=', self.company_id.id)])
        categories = self._categories()
        for autre in autres:
            commun = (self.compte_charge_ids & autre.compte_charge_ids)[:1] \
                or (categories & autre._categories())[:1]
            if not commun and self._par_fournisseur() and \
                    autre._par_fournisseur():
                commun = (self._partenaires() & autre._partenaires())[:1]
            if not commun:
                # Une par categorie, l'autre par compte : les memes achats ?
                jour = self.env['tresorerie.plan']._tdb_aujourdhui(
                    self.company_id)
                commun = (self._lignes_observees(jour)
                          & autre._lignes_observees(jour))[:1].move_id
            if commun:
                raise ValidationError(_(
                    "%(commun)s est deja dans la famille « %(autre)s » : le "
                    "besoin serait compte deux fois.",
                    commun=commun.display_name, autre=autre.name))
        for recurrent in self.env['tresorerie.recurrent'].sudo().search([
                ('company_id', '=', self.company_id.id),
                ('remplacement', '=', 'facture')]):
            commun = self._commun_avec_recurrent(recurrent)
            if commun:
                raise ValidationError(_(
                    "%(commun)s est deja suivi par la depense recurrente "
                    "« %(autre)s » : le besoin serait compte deux fois.",
                    commun=commun.display_name, autre=recurrent.name))

    def _commun_avec_recurrent(self, recurrent):
        self.ensure_one()
        if recurrent.compte_charge_ids:
            return (self.compte_charge_ids & recurrent.compte_charge_ids)[:1]
        # Recurrente sans compte : toute facture de ce fournisseur.
        return (self._fournisseurs()
                & recurrent.partner_id.commercial_partner_id)[:1]

    # ------------------------------------------------------------------
    # Lignes de la famille
    # ------------------------------------------------------------------
    def _par_fournisseur(self):
        self.ensure_one()
        return not (self.categ_ids or self.compte_charge_ids)

    def _partenaires(self):
        return self.partner_ids.sudo().commercial_partner_id

    def _categories(self):
        Categorie = self.env['product.category'].sudo()
        if not self.categ_ids:
            return Categorie
        return Categorie.search([('id', 'child_of', self.categ_ids.ids)])

    def _lignes_facturees(self, debut, fin):
        """Lignes comptabilisees de la famille sur la periode : factures,
        recus et avoirs fournisseurs, et achats payes directement en caisse
        ou en banque sur un compte de la famille."""
        self.ensure_one()
        base = Domain([
            ('company_id', '=', self.company_id.id),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', 'product'),
        ])
        factures = Domain([
            ('move_type', 'in', ('in_invoice', 'in_refund', 'in_receipt')),
            ('move_id.invoice_date', '>=', debut),
            ('move_id.invoice_date', '<=', fin),
        ])
        if self._par_fournisseur():
            domain = factures & Domain(
                'partner_id', 'child_of', self._partenaires().ids)
        else:
            domain = Domain.FALSE
            if self.categ_ids:
                domain |= factures & Domain(
                    'product_id.categ_id', 'child_of', self.categ_ids.ids)
            if self.compte_charge_ids:
                comptant = Domain([
                    ('move_type', '=', 'entry'),
                    ('journal_id.type', 'in', ('bank', 'cash')),
                    ('date', '>=', debut), ('date', '<=', fin)])
                domain |= (factures | comptant) & Domain(
                    'account_id', 'in', self.compte_charge_ids.ids)
        return self.env['account.move.line'].sudo().search(base & domain)

    def _lignes_observees(self, jour):
        """Lignes de la famille sur les periodes observees et la periode en
        cours."""
        return self._lignes_facturees(self._periodes_passees(jour)[0][0],
                                      jour)

    @api.model
    def _jour_achat(self, ligne):
        return ligne.move_id.invoice_date or ligne.date

    @api.model
    def _montant_facture(self, ligne):
        """TTC de la ligne en devise de la societe, avoir en negatif."""
        if not ligne.price_subtotal:
            return ligne.balance
        return ligne.balance * ligne.price_total / ligne.price_subtotal

    def _article_convient(self, article, partner, categories=None):
        """L'article d'une commande ou d'un achat direct est-il de la
        famille ? (il ne porte pas encore de compte)"""
        self.ensure_one()
        if self._par_fournisseur():
            return partner.commercial_partner_id in self._partenaires()
        if article and self.categ_ids and article.categ_id in (
                categories if categories is not None else self._categories()):
            return True
        if article and self.compte_charge_ids:
            compte = article.product_tmpl_id.with_company(
                self.company_id)._get_product_accounts().get('expense')
            return bool(compte) and compte in self.compte_charge_ids
        return False

    def _fournisseurs(self):
        """Fournisseurs habituels : ceux de la fiche, a defaut ceux des
        factures des periodes observees."""
        self.ensure_one()
        if self.partner_ids:
            return self._partenaires()
        jour = self.env['tresorerie.plan']._tdb_aujourdhui(self.company_id)
        return self._lignes_observees(jour).partner_id.commercial_partner_id

    # ------------------------------------------------------------------
    # Besoin
    # ------------------------------------------------------------------
    def _periode_de(self, jour):
        """(debut, fin) de la semaine ou du mois de ``jour``."""
        self.ensure_one()
        if self.periode == 'mois':
            debut = jour.replace(day=1)
            return debut, debut + relativedelta(months=1, days=-1)
        debut = calc.lundi(jour)
        return debut, debut + timedelta(days=6)

    def _periodes_passees(self, jour):
        """Les ``nb_periodes`` periodes completes avant celle de ``jour``,
        de la plus ancienne a la plus recente."""
        periodes = []
        debut = self._periode_de(jour)[0]
        for __ in range(max(1, self.nb_periodes)):
            periode = self._periode_de(debut - timedelta(days=1))
            periodes.insert(0, periode)
            debut = periode[0]
        return periodes

    def _periodes_a_venir(self, jour, horizon):
        periodes = []
        debut, fin = self._periode_de(jour)
        while debut <= horizon:
            periodes.append((debut, fin))
            debut, fin = self._periode_de(fin + timedelta(days=1))
        return periodes

    def _estimer(self, jour):
        """(besoin par periode, texte d'explication)."""
        self.ensure_one()
        unite = _("semaine(s)") if self.periode == 'semaine' else _("mois")
        if self.methode == 'manuel':
            return self.montant, _("montant saisi")
        periodes = self._periodes_passees(jour)
        achats = dict.fromkeys(periodes, 0.0)
        for ligne in self._lignes_facturees(periodes[0][0], periodes[-1][1]):
            achats[self._periode_de(self._jour_achat(ligne))] += \
                self._montant_facture(ligne)
        valeurs = [max(0.0, achats[p]) for p in periodes]
        # Les periodes d'avant le premier achat connu ne disent rien.
        while valeurs and valeurs[0] < 0.5:
            valeurs.pop(0)
        if not valeurs:
            return 0.0, _("aucun achat sur les %(nb)s dernier(e)s "
                          "%(unite)s", nb=len(periodes), unite=unite)
        moyenne, __, retirees = calc.moyenne_reduite(valeurs)
        return moyenne, _(
            "moyenne de %(nb)s %(unite)s%(extremes)s",
            nb=len(valeurs), unite=unite,
            extremes=_(", plus faible et plus forte retirees")
            if retirees else "")

    @api.depends('methode', 'montant', 'periode', 'nb_periodes', 'categ_ids',
                 'compte_charge_ids', 'partner_ids', 'company_id')
    def _compute_besoin(self):
        for famille in self:
            if famille.methode != 'manuel' and (
                    not famille.company_id or not (
                        famille.categ_ids or famille.compte_charge_ids
                        or famille.partner_ids)):
                famille.besoin, famille.besoin_detail = 0.0, False
                continue
            besoin, detail = famille._estimer(
                self.env['tresorerie.plan']._tdb_aujourdhui(
                    famille.company_id))
            famille.besoin, famille.besoin_detail = besoin, detail
