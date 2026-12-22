# -*- coding: utf-8 -*-
import calendar
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .tresorerie_rubrique import PRIORITES


class TresorerieRecurrent(models.Model):
    """Depense recurrente estimee (loyer, SBEE, honoraires OLA, paie, CNSS,
    impots...).

    Chaque periode porte une estimation tant que la piece reelle n'est pas
    comptabilisee sur la periode. Deux sortes de pieces la remplacent :

    - ``facture`` : une facture ou un recu du fournisseur (et de la meme
      nature si des comptes de charge sont indiques). Son reste a payer entre
      dans le plan par les factures ouvertes ; une facture compensee (OLA)
      n'y entre plus.
    - ``ecriture`` : l'ecriture qui constate la dette sur des comptes de
      dette (paie sur 422, CNSS sur 431, ITS sur 447...), reglee sans facture
      fournisseur. Le reste du sur ces comptes entre dans le plan par la
      depense recurrente elle-meme, jusqu'a son reglement ; ces comptes
      sortent des dettes fournisseurs pour ne pas etre comptes deux fois.
    """
    _name = 'tresorerie.recurrent'
    _description = "Depense recurrente"
    _inherit = ['tresorerie.societe.mixin', 'mail.thread']
    _order = 'sequence, name'
    _check_company_auto = True

    name = fields.Char(string="Libelle", required=True, tracking=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True, tracking=True)
    company_id = fields.Many2one(
        'res.company', string="Societe", required=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    remplacement = fields.Selection(
        [('facture', "Facture ou recu du fournisseur"),
         ('ecriture', "Ecriture sur des comptes de dette")],
        string="Remplacee par", required=True, default='facture',
        tracking=True,
        help="Facture : loyer, SBEE, honoraires... Ecriture : paie, CNSS, "
             "impots, regles sans facture fournisseur. L'estimation tombe des "
             "que l'ecriture qui constate la dette (au credit de l'un des "
             "comptes de dette) est comptabilisee sur la periode ; le reste "
             "du sur ces comptes reste alors prevu jusqu'a son reglement.")
    partner_id = fields.Many2one('res.partner', string="Fournisseur",
                                 tracking=True, check_company=True)
    rubrique_id = fields.Many2one(
        'tresorerie.rubrique', string="Rubrique", required=True,
        tracking=True, domain="[('sens', 'in', ('sortie', 'les_deux'))]",
        default=lambda self: self.env.ref(
            'plan_tresorerie.rubrique_charges_fixes', raise_if_not_found=False))
    priorite = fields.Selection(PRIORITES, string="Priorite", tracking=True,
                                default='p1')
    montant = fields.Monetary(string="Montant estime", required=True,
                              tracking=True)
    periodicite = fields.Selection(
        [('1', "Mensuelle"), ('2', "Bimestrielle"), ('3', "Trimestrielle"),
         ('6', "Semestrielle"), ('12', "Annuelle")],
        string="Periodicite", required=True, default='1', tracking=True)
    jour_echeance = fields.Integer(
        string="Jour d'echeance", default=10, required=True, tracking=True,
        help="Jour du premier mois de la periode ou le reglement est "
             "attendu (ramene au dernier jour du mois si besoin).")
    date_debut = fields.Date(string="Premiere periode", required=True,
                             tracking=True,
                             default=lambda self: fields.Date.context_today(
                                 self).replace(day=1))
    date_fin = fields.Date(string="Derniere periode", tracking=True)
    decalage_facture = fields.Integer(
        string="Piece emise en avance (jours)", default=0, tracking=True,
        help="Une facture ou une ecriture datee jusqu'a ce nombre de jours "
             "avant le debut de la periode lui est rattachee (fenetre decalee "
             "d'autant : chaque piece ne remplace qu'une seule periode). "
             "ex. ITS de novembre comptabilise le 30/11 et paye le 10/12 : "
             "30 jours.")
    compte_charge_ids = fields.Many2many(
        'account.account', string="Comptes de charge (nature)",
        check_company=True,
        help="Facultatif. Une facture ne remplace l'estimation que si l'une "
             "de ses lignes porte l'un de ces comptes. Vide : toute facture "
             "du fournisseur sur la periode la remplace.")
    compte_dette_ids = fields.Many2many(
        'account.account', 'tresorerie_recurrent_compte_dette_rel',
        'recurrent_id', 'account_id', string="Comptes de dette",
        check_company=True,
        domain="[('account_type', 'in', ('liability_current', "
               "'liability_non_current', 'liability_payable'))]",
        help="Comptes ou la dette est constatee puis soldee par le "
             "reglement : 422 (salaires nets), 431 (CNSS), 447 (ITS, VPS)... "
             "Lettrables ou non : le reste du se lit sur leur solde.")
    compte_id = fields.Many2one('tresorerie.compte', string="Compte de "
                                "reglement", check_company=True)
    note = fields.Text(string="Notes")

    _montant_positif = models.Constraint('CHECK (montant > 0)',
                                         "Le montant estime doit etre "
                                         "positif.")

    @api.constrains('jour_echeance')
    def _check_jour(self):
        for recurrent in self:
            if not 1 <= recurrent.jour_echeance <= 31:
                raise ValidationError(_(
                    "Le jour d'echeance est compris entre 1 et 31."))

    @api.constrains('remplacement', 'partner_id', 'compte_dette_ids',
                    'compte_charge_ids', 'active', 'company_id')
    def _check_remplacement(self):
        AML = self.env['account.move.line'].sudo()
        for recurrent in self:
            if recurrent.remplacement == 'facture':
                if not recurrent.partner_id:
                    raise ValidationError(_(
                        "%s : indiquez le fournisseur dont la facture "
                        "remplace l'estimation.", recurrent.name))
                if recurrent.active:
                    for famille in self.env['tresorerie.achat.famille'] \
                            .sudo().search([('company_id', '=',
                                             recurrent.company_id.id)]):
                        commun = famille._commun_avec_recurrent(recurrent)
                        if commun:
                            raise ValidationError(_(
                                "%(commun)s est deja suivi par la famille "
                                "d'achats « %(autre)s » : la depense serait "
                                "comptee deux fois.",
                                commun=commun.display_name,
                                autre=famille.name))
                continue
            comptes = recurrent.compte_dette_ids
            if not comptes:
                raise ValidationError(_(
                    "%s : indiquez les comptes de dette dont l'ecriture "
                    "remplace l'estimation.", recurrent.name))
            autres = comptes.filtered(
                lambda c: not (c.account_type or '').startswith('liability'))
            if autres:
                raise ValidationError(_(
                    "%(compte)s n'est pas un compte de dette (passif).",
                    compte=autres[0].display_name))
            fournisseurs = AML.search([
                ('account_id', 'in', comptes.ids),
                ('display_type', '=', 'payment_term'),
                ('move_id.move_type', 'in',
                 ('in_invoice', 'in_refund', 'in_receipt')),
            ], limit=1)
            if fournisseurs:
                raise ValidationError(_(
                    "%(compte)s recoit les factures fournisseurs : il est deja "
                    "suivi par les dettes fournisseurs du plan.",
                    compte=fournisseurs.account_id.display_name))
            if not recurrent.active:
                continue
            doublon = self.sudo().search([
                ('id', '!=', recurrent.id),
                ('company_id', '=', recurrent.company_id.id),
                ('remplacement', '=', 'ecriture'),
                ('compte_dette_ids', 'in', comptes.ids),
            ], limit=1)
            if doublon:
                commun = comptes & doublon.compte_dette_ids
                raise ValidationError(_(
                    "%(compte)s suit deja la depense recurrente %(autre)s : un "
                    "compte de dette ne suit qu'une seule depense.",
                    compte=commun[0].display_name, autre=doublon.name))

    def _periodes(self, date_debut, date_fin):
        """Periodes ``(debut, fin, echeance)`` qui recoupent l'intervalle."""
        self.ensure_one()
        pas = int(self.periodicite)
        debut = self.date_debut.replace(day=1)
        periodes = []
        while debut <= date_fin:
            fin = debut + relativedelta(months=pas, days=-1)
            if self.date_fin and debut > self.date_fin:
                break
            if fin >= date_debut:
                dernier = calendar.monthrange(debut.year, debut.month)[1]
                echeance = date(debut.year, debut.month,
                                min(self.jour_echeance, dernier))
                periodes.append((debut, fin, echeance))
            debut += relativedelta(months=pas)
        return periodes

    def _fenetre(self, debut, fin):
        decalage = timedelta(days=max(0, self.decalage_facture))
        return debut - decalage, fin - decalage

    def _facture_de_la_periode(self, debut, fin):
        """Facture ou recu fournisseur comptabilise qui remplace
        l'estimation."""
        self.ensure_one()
        de, a = self._fenetre(debut, fin)
        domain = [
            ('company_id', '=', self.company_id.id),
            ('move_type', 'in', ('in_invoice', 'in_receipt')),
            ('state', '=', 'posted'),
            ('partner_id.commercial_partner_id', '=',
             self.partner_id.commercial_partner_id.id),
            ('invoice_date', '>=', de),
            ('invoice_date', '<=', a),
        ]
        if self.compte_charge_ids:
            domain.append(('invoice_line_ids.account_id', 'in',
                           self.compte_charge_ids.ids))
        return self.env['account.move'].sudo().search(domain, limit=1)

    def _dette_de_la_periode(self, debut, fin):
        """Dette constatee sur la periode : credits comptabilises sur les
        comptes de dette dans sa fenetre, hors ecritures extournees et leurs
        extournes (une paie annulee ne remplace pas l'estimation)."""
        self.ensure_one()
        de, a = self._fenetre(debut, fin)
        lignes = self.env['account.move.line'].sudo().search([
            ('company_id', '=', self.company_id.id),
            ('parent_state', '=', 'posted'),
            ('account_id', 'in', self.compte_dette_ids.ids),
            ('balance', '<', 0),
            ('date', '>=', de),
            ('date', '<=', a),
            ('move_id.reversed_entry_id', '=', False),
            ('move_id.reversal_move_ids', '=', False),
        ])
        return -sum(lignes.mapped('balance'))
