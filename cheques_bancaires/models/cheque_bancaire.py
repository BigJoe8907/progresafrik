# -*- coding: utf-8 -*-
"""Registre des cheques, emis comme recus.

Un cheque emis vient d'un carnet : son numero existe dans le systeme avant
tout paiement, et c'est ce qui permet de le choisir plutot que de le retaper.
Un cheque recu n'a pas de carnet : il est saisi a la remise, avec la banque
tiree et le tireur.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

# Etats depuis lesquels le cheque peut encore etre rattache a un paiement.
ETATS_LIBRES = ('disponible', 'affecte')

# Motifs d'annulation ou de rejet, repris sur le proces-verbal.
MOTIFS = [
    ('mal_libelle', "Mal libelle"),
    ('chiffres_lettres', "Ecart chiffres / lettres"),
    ('refus_banque', "Refuse par la banque"),
    ('perdu', "Perdu ou vole"),
    ('deteriore', "Deteriore"),
    ('autre', "Autre"),
]


class ChequeBancaire(models.Model):
    _name = 'cheque.bancaire'
    _description = "Cheque bancaire"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'journal_id, numero'

    numero = fields.Char(
        string="Numero", required=True, index='trigram', tracking=True,
        copy=False)
    sens = fields.Selection([
        ('emis', "Emis"),
        ('recu', "Recu"),
    ], string="Sens", required=True, default='emis', tracking=True)

    carnet_id = fields.Many2one(
        'cheque.carnet', string="Carnet", ondelete='cascade', index=True,
        copy=False)
    serie = fields.Char(
        string="Numero de serie", related='carnet_id.serie', store=True,
        help="Serie du chequier (ex. ECB), affichee devant le numero.")
    journal_id = fields.Many2one(
        'account.journal', string="Journal de banque",
        compute='_compute_journal_id', store=True, readonly=False,
        domain="[('type', '=', 'bank')]", index=True, tracking=True,
        help="Cheques emis : le compte tire. Cheques recus : le compte "
             "d'encaissement.")
    company_id = fields.Many2one(
        related='journal_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(
        'res.currency', compute='_compute_currency_id')
    bank_id = fields.Many2one(
        'res.bank', string="Banque", compute='_compute_bank_id',
        store=True, readonly=False,
        help="Cheques recus : banque tiree, celle du client.")

    type_cheque = fields.Selection(
        related='carnet_id.type_cheque', store=True, string="Type de cheque")
    pour_compte_de_id = fields.Many2one(
        related='carnet_id.pour_compte_de_id', store=True, index=True,
        string="Pour le compte de")

    partner_id = fields.Many2one(
        'res.partner', string="Tiers", tracking=True,
        help="Beneficiaire pour un cheque emis, tireur pour un cheque recu.")
    montant = fields.Monetary(
        string="Montant", currency_field='currency_id', tracking=True)
    montant_lettres = fields.Char(
        string="Montant en lettres", compute='_compute_montant_lettres',
        help="A recopier tel quel sur le cheque : un ecart entre chiffres et "
             "lettres fait refuser le cheque par la banque.")

    # Cheque au porteur : celui qui le presente l'encaisse. La decharge
    # signee du beneficiaire est la seule preuve de remise.
    decharge_requise = fields.Boolean(
        string="Decharge requise", compute='_compute_decharge', store=True)
    decharge_fichier = fields.Binary(
        string="Decharge", attachment=True, copy=False)
    decharge_nom_fichier = fields.Char(string="Nom du fichier de decharge")
    decharge_date = fields.Date(string="Decharge signee le", tracking=True)
    decharge_signataire = fields.Char(
        string="Signee par", tracking=True,
        help="Nom de la personne qui a recu le cheque et signe la decharge.")
    decharge_manquante = fields.Boolean(
        string="Decharge manquante", compute='_compute_decharge', store=True,
        help="Cheque au porteur remis sans decharge jointe.")

    # Annulation / rejet : le numero reste dans la sequence avec son motif et
    # son proces-verbal ; le cheque de remplacement est relie au precedent.
    motif = fields.Selection(
        MOTIFS, string="Motif", tracking=True, copy=False)
    pv_fichier = fields.Binary(
        string="Proces-verbal", attachment=True, copy=False)
    pv_nom_fichier = fields.Char(string="Nom du fichier du PV")
    payment_origine_id = fields.Many2one(
        'account.payment', string="Paiement d'origine", readonly=True,
        copy=False, index='btree_not_null', ondelete='set null',
        help="Paiement que ce cheque reglait avant d'etre annule ou rejete, "
             "puis remplace.")
    remplace_par_id = fields.Many2one(
        'cheque.bancaire', string="Remplace par", readonly=True, copy=False,
        index='btree_not_null', ondelete='set null')
    remplace_id = fields.Many2one(
        'cheque.bancaire', string="Remplace le cheque",
        compute='_compute_remplace_id')

    date_emission = fields.Date(string="Date d'emission", tracking=True)
    date_echeance = fields.Date(
        string="Date d'echeance",
        help="Renseignee pour un cheque post-date : le cheque ne doit pas "
             "etre presente avant cette date.")
    date_encaissement = fields.Date(string="Date d'encaissement", readonly=True)

    state = fields.Selection([
        ('disponible', "Disponible"),
        ('affecte', "Affecte"),
        ('emis', "Emis"),
        ('encaisse', "Encaisse"),
        ('rejete', "Rejete"),
        ('annule', "Annule"),
    ], string="Etat", default='disponible', required=True, tracking=True,
        copy=False,
        help="Disponible : cheque vierge en carnet.\n"
             "Affecte : rattache a un paiement encore en brouillon.\n"
             "Emis : le paiement est comptabilise, ou le cheque est en "
             "portefeuille pour un cheque recu.\n"
             "Encaisse : la ligne de releve portant ce numero a ete "
             "rapprochee.\n"
             "Rejete : cheque impaye revenu de la banque.")

    payment_id = fields.Many2one(
        'account.payment', string="Paiement", readonly=True, copy=False,
        index='btree_not_null', ondelete='set null')
    statement_line_id = fields.Many2one(
        'account.bank.statement.line', string="Ligne de releve",
        readonly=True, copy=False, index='btree_not_null',
        ondelete='set null')
    note = fields.Text(string="Note")

    _numero_carnet_uniq = models.Constraint(
        'unique (carnet_id, numero)',
        "Ce numero existe deja dans ce carnet.",
    )
    _payment_uniq = models.Constraint(
        'unique (payment_id)',
        "Ce cheque est deja rattache a un autre paiement.",
    )

    # ------------------------------------------------------------------ calculs
    @api.depends('numero', 'partner_id', 'serie')
    def _compute_display_name(self):
        for cheque in self:
            base = ("%s %s" % (cheque.serie, cheque.numero)) if cheque.serie else cheque.numero
            tiers = cheque.partner_id.display_name
            cheque.display_name = ("%s - %s" % (base, tiers)) if tiers else base

    @api.depends('carnet_id')
    def _compute_journal_id(self):
        for cheque in self:
            if cheque.carnet_id:
                cheque.journal_id = cheque.carnet_id.journal_id
            elif not cheque.journal_id:
                cheque.journal_id = False

    @api.depends('carnet_id')
    def _compute_bank_id(self):
        for cheque in self:
            if cheque.carnet_id:
                cheque.bank_id = cheque.carnet_id.bank_id

    @api.depends('journal_id')
    def _compute_currency_id(self):
        for cheque in self:
            cheque.currency_id = (
                cheque.journal_id.currency_id
                or cheque.company_id.currency_id
                or self.env.company.currency_id)

    @api.depends('montant', 'currency_id')
    def _compute_montant_lettres(self):
        for cheque in self:
            cheque.montant_lettres = cheque.currency_id.amount_to_text(
                cheque.montant) if cheque.montant else False

    @api.depends('sens', 'type_cheque', 'state', 'decharge_fichier')
    def _compute_decharge(self):
        for cheque in self:
            cheque.decharge_requise = \
                cheque.sens == 'emis' and cheque.type_cheque == 'porteur'
            cheque.decharge_manquante = (
                cheque.decharge_requise
                and cheque.state in ('emis', 'encaisse')
                and not cheque.decharge_fichier)

    def _compute_remplace_id(self):
        precedents = self.search([('remplace_par_id', 'in', self.ids)])
        par_remplacant = {c.remplace_par_id.id: c for c in precedents}
        for cheque in self:
            cheque.remplace_id = par_remplacant.get(
                cheque.id, self.env['cheque.bancaire'])

    # ------------------------------------------------------------------ controles
    @api.constrains('numero', 'sens')
    def _check_numero(self):
        # `account_check_printing` refuse un numero de cheque non numerique :
        # autant le refuser ici, ou l'utilisateur comprend encore de quoi on
        # parle.
        for cheque in self.filtered(lambda c: c.sens == 'emis'):
            if not (cheque.numero or '').isdecimal():
                raise ValidationError(_(
                    "Le numero d'un cheque emis doit etre compose de chiffres "
                    "uniquement : %s", cheque.numero))

    @api.constrains('numero', 'journal_id', 'sens')
    def _check_numero_unique_par_journal(self):
        """Un numero de cheque emis est unique sur un compte bancaire.

        Le standard impose la meme regle sur `account.payment.check_number` :
        si on la laissait passer ici, l'erreur remonterait au moment du
        paiement, sans dire quel autre cheque est en cause.
        """
        for cheque in self.filtered(lambda c: c.sens == 'emis' and c.journal_id):
            double = self.search([
                ('id', '!=', cheque.id),
                ('sens', '=', 'emis'),
                ('journal_id', '=', cheque.journal_id.id),
                ('numero', '=', cheque.numero),
                ('state', '!=', 'annule'),
            ], limit=1)
            if double:
                raise ValidationError(_(
                    "Le cheque %(numero)s existe deja sur le journal "
                    "%(journal)s (carnet %(carnet)s).",
                    numero=cheque.numero,
                    journal=cheque.journal_id.display_name,
                    carnet=double.carnet_id.name or _("aucun")))

    # ------------------------------------------------------------------ cycle de vie
    def _affecter(self, payment):
        """Rattache le cheque a un paiement encore en brouillon."""
        libelles = dict(self._fields['state'].selection)
        for cheque in self:
            if cheque.payment_id and cheque.payment_id != payment:
                raise UserError(_(
                    "Le cheque %(numero)s est deja rattache au paiement "
                    "%(paiement)s.", numero=cheque.numero,
                    paiement=cheque.payment_id.display_name))
            if cheque.state not in ETATS_LIBRES:
                raise UserError(_(
                    "Le cheque %(numero)s n'est pas disponible (etat : "
                    "%(etat)s).",
                    numero=cheque.numero, etat=libelles[cheque.state]))
            cheque.write({
                'state': 'affecte',
                'payment_id': payment.id,
                'partner_id': payment.partner_id.id or cheque.partner_id.id,
                'montant': payment.amount,
                'date_emission': payment.date,
            })

    def _emettre(self):
        """Le paiement est comptabilise : le cheque est parti."""
        for cheque in self.filtered(lambda c: c.state in ETATS_LIBRES):
            cheque.state = 'emis'

    def _encaisser(self, statement_line):
        # Rejouable : le lettrage passe aussi par la synchronisation sur
        # `account.partial.reconcile`, le message ne doit pas s'y doubler.
        for cheque in self.filtered(
                lambda c: not (c.state == 'encaisse'
                               and c.statement_line_id == statement_line)):
            cheque.write({
                'state': 'encaisse',
                'statement_line_id': statement_line.id,
                'date_encaissement': statement_line.date,
            })
            cheque.message_post(body=_(
                "Encaisse par la ligne de releve du %(date)s (%(montant)s).",
                date=fields.Date.to_string(statement_line.date),
                montant=statement_line.amount))

    def _desencaisser(self):
        """Le rapprochement avec le releve a ete defait : le cheque est de
        nouveau en circulation."""
        for cheque in self.filtered(lambda c: c.state == 'encaisse'):
            cheque.write({
                'state': 'emis',
                'statement_line_id': False,
                'date_encaissement': False,
            })
            cheque.message_post(body=_(
                "Rapprochement avec le releve annule : cheque de nouveau en "
                "circulation."))

    # ------------------------------------------------------------------ actions
    def action_liberer(self):
        """Remet un cheque non consomme a disposition."""
        for cheque in self:
            if cheque.payment_id and cheque.payment_id.state == 'paid':
                raise UserError(_(
                    "Le cheque %s est rattache a un paiement comptabilise. "
                    "Annulez d'abord le paiement.", cheque.numero))
            if cheque.state == 'encaisse':
                raise UserError(_(
                    "Le cheque %s est encaisse : il ne peut plus etre libere.",
                    cheque.numero))
            cheque.write({
                'state': 'disponible' if cheque.carnet_id else 'emis',
                'payment_id': False,
                'montant': 0.0,
                'date_emission': False,
            })
            cheque.message_post(body=_("Cheque libere."))

    def _detacher(self, etat):
        """Sort le cheque de son paiement en gardant la trace du paiement.

        L'etat change AVANT que le paiement ne lache le cheque : sinon
        `account.payment.write` verrait un cheque encore « affecte » et le
        remettrait a disposition, alors qu'il est parti a la corbeille.
        """
        for cheque in self:
            paiement = cheque.payment_id
            cheque.write({
                'state': etat,
                'payment_id': False,
                'payment_origine_id': paiement.id or cheque.payment_origine_id.id,
            })
            # Le paiement doit etre libere en base avant qu'un remplacant ne
            # s'y rattache : sinon l'ordre d'ecriture choisi par l'ORM peut
            # poser le remplacant d'abord et heurter l'unicite du paiement.
            cheque.flush_recordset(['payment_id'])
            if paiement.cheque_id == cheque:
                paiement.cheque_id = False

    def action_annuler(self):
        """Annulation simple : cheque vierge, ou rattache a un paiement encore
        en brouillon. Un cheque deja remis passe par l'assistant, qui traite
        aussi le paiement."""
        for cheque in self:
            if cheque.state in ('emis', 'encaisse'):
                raise UserError(_(
                    "Le cheque %s a ete remis : utilisez « Annuler / "
                    "remplacer » pour traiter aussi son paiement.",
                    cheque.numero))
            cheque._detacher('annule')

    def action_rejeter(self):
        """Cheque impaye revenu de la banque."""
        for cheque in self:
            if cheque.state not in ('emis', 'encaisse'):
                raise UserError(_(
                    "Seul un cheque emis ou encaisse peut etre rejete "
                    "(cheque %s).", cheque.numero))
            cheque.state = 'rejete'
            cheque.message_post(body=_("Cheque rejete par la banque."))

    def _ouvrir_assistant(self, operation):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Rejeter le cheque %s", self.numero)
            if operation == 'rejeter'
            else _("Annuler le cheque %s", self.numero),
            'res_model': 'cheque.annulation.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_cheque_id': self.id,
                'default_operation': operation,
            },
        }

    def action_assistant_annuler(self):
        return self._ouvrir_assistant('annuler')

    def action_assistant_rejeter(self):
        return self._ouvrir_assistant('rejeter')

    def action_remettre_disponible(self):
        for cheque in self.filtered(lambda c: c.state == 'annule'):
            if not cheque.carnet_id:
                raise UserError(_(
                    "Un cheque recu ne revient pas a l'etat disponible."))
            if cheque.remplace_par_id:
                raise UserError(_(
                    "Le cheque %(numero)s a deja ete remplace par le "
                    "%(remplacant)s : il ne peut plus servir.",
                    numero=cheque.numero,
                    remplacant=cheque.remplace_par_id.numero))
            cheque.write({
                'state': 'disponible',
                'payment_id': False,
                'motif': False,
            })

    def action_voir_paiement(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.payment',
            'res_id': (self.payment_id or self.payment_origine_id).id,
            'view_mode': 'form',
        }

    def unlink(self):
        engages = self.filtered(
            lambda c: c.payment_id or c.payment_origine_id
            or c.statement_line_id)
        if engages:
            raise UserError(_(
                "Les cheques %s ont servi a un paiement ou a un "
                "rapprochement : ils ne peuvent pas etre supprimes.",
                ", ".join(engages[:5].mapped('numero'))))
        return super().unlink()
