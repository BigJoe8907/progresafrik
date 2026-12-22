# -*- coding: utf-8 -*-
"""Acompte de commande encaissé au point de vente.

Un acompte n'est PAS une commande POS : la normalisation DGI est déclenchée
automatiquement sur toute `pos.order` payée, or un acompte ne doit pas donner
lieu à un reçu normalisé (la vente n'a pas encore eu lieu). L'acompte est donc
un document autonome :

- à l'encaissement : AUCUNE écriture. En espèces, un mouvement de caisse de
  session est créé : l'argent est dans le tiroir, il fait partie de la recette
  du jour et il est attendu au décompte ;
- à la CLÔTURE de la session : Odoo passe les écritures de la session et les
  acomptes suivent — débit de la trésorerie (571 via le compte transitoire du
  journal de caisse, soldé par lettrage), crédit du compte d'avances clients
  (419100) ;
- au retrait : la vente est FACTURÉE et réglée par le mode de paiement POS
  « Acompte » (compte d'encaissements en attente = 419100). À la clôture,
  l'avance est soldée par le compte client : débit 419100 / crédit 411 ;
- en cas de non-retrait : remboursement du solde en caisse (sortie de caisse
  immédiate, écriture inverse à la clôture).
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class PosAcompte(models.Model):
    _name = 'pos.acompte'
    _description = "Acompte de commande (point de vente)"
    _inherit = ['mail.thread']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default="/", copy=False,
                       readonly=True, index=True)
    date = fields.Datetime(string="Date", readonly=True,
                           default=lambda self: fields.Datetime.now())
    partner_id = fields.Many2one('res.partner', string="Client", required=True,
                                 index=True, tracking=True)
    amount = fields.Monetary(string="Acompte versé", required=True,
                             tracking=True)
    amount_used = fields.Monetary(string="Imputé sur ventes",
                                  compute='_compute_amounts', store=True)
    amount_refunded = fields.Monetary(string="Remboursé", readonly=True,
                                      copy=False)
    refund_amount_posted = fields.Monetary(
        string="Remboursement comptabilisé", readonly=True, copy=False,
        help="Part du remboursement déjà passée en comptabilité (à la clôture "
             "de la session).")
    amount_residual = fields.Monetary(string="Solde disponible",
                                      compute='_compute_amounts', store=True)
    state = fields.Selection([
        ('open', "En cours"), ('used', "Soldé"), ('refunded', "Remboursé")],
        string="État", compute='_compute_amounts', store=True, tracking=True)
    note = fields.Text(string="Commande du client",
                       help="Contenu de la commande, précisions de "
                            "fabrication, coordonnées — reprises sur le reçu "
                            "d'acompte.")
    date_pickup = fields.Date(string="Retrait prévu", tracking=True)
    payment_method_id = fields.Many2one(
        'pos.payment.method', string="Mode de paiement", required=True,
        help="Mode par lequel le client a versé l'acompte.")
    session_id = fields.Many2one('pos.session', string="Session de caisse",
                                 readonly=True)
    refund_session_id = fields.Many2one(
        'pos.session', string="Session du remboursement", readonly=True,
        copy=False)
    refund_date = fields.Datetime(
        string="Date du remboursement", readonly=True, copy=False,
        help="Moment ou l'argent est ressorti de la caisse. La date de "
             "l'ecriture ne suffit pas : elle est passee a la cloture de "
             "session, parfois le lendemain.")
    config_id = fields.Many2one('pos.config', string="Point de vente",
                                related='session_id.config_id', store=True)
    user_id = fields.Many2one('res.users', string="Encaissé par",
                              readonly=True, default=lambda self: self.env.user)
    move_id = fields.Many2one('account.move', string="Écriture d'acompte",
                              readonly=True, copy=False)
    refund_move_id = fields.Many2one('account.move',
                                     string="Écriture de remboursement",
                                     readonly=True, copy=False)
    statement_line_id = fields.Many2one(
        'account.bank.statement.line', string="Entrée de caisse",
        readonly=True, copy=False)
    refund_statement_line_id = fields.Many2one(
        'account.bank.statement.line', string="Sortie de caisse (remb.)",
        readonly=True, copy=False)
    refund_reason = fields.Char(string="Motif du remboursement", readonly=True,
                                copy=False)
    usage_ids = fields.One2many('pos.acompte.usage', 'acompte_id',
                                string="Imputations", readonly=True)
    company_id = fields.Many2one('res.company', string="Société", required=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id',
                                  string="Devise")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'pos.acompte') or '/'
        return super().create(vals_list)

    def unlink(self):
        posted = self.filtered(lambda a: a.move_id or a.usage_ids)
        if posted:
            raise UserError(_(
                "Ces acomptes sont comptabilisés ou déjà imputés et ne peuvent "
                "pas être supprimés : %s. Utilisez le remboursement.",
                ", ".join(posted.mapped('name'))))
        return super().unlink()

    @api.depends('amount', 'amount_refunded', 'usage_ids.amount')
    def _compute_amounts(self):
        for rec in self:
            used = sum(rec.usage_ids.mapped('amount'))
            residual = (rec.amount or 0.0) - used - (rec.amount_refunded or 0.0)
            rec.amount_used = used
            rec.amount_residual = residual
            rounding = rec.currency_id.rounding or 0.01
            if residual > rounding / 2.0:
                rec.state = 'open'
            elif rec.amount_refunded:
                rec.state = 'refunded'
            else:
                rec.state = 'used'

    def action_recompute_amounts(self):
        """Recalcule les soldes à partir des imputations réellement présentes.

        `amount_used`, `amount_residual` et `state` sont des calculés STOCKÉS
        qui dépendent de `usage_ids`. Or `pos.acompte.usage` référence la
        commande et le paiement avec un ``ondelete='cascade'`` : quand l'un des
        deux est supprimé, PostgreSQL efface l'imputation sans que l'ORM ne le
        sache, et les trois champs restent figés sur la valeur d'avant. L'acompte
        paraît soldé alors que le client dispose encore de son argent.

        Les surcharges de `unlink` sur `pos.order` et `pos.payment` empêchent
        désormais ce décalage. Cette action répare les acomptes déjà touchés, et
        rattrape les chemins de suppression qui contourneraient l'ORM (session
        supprimée, SQL direct).

        Sans sélection, l'action traite tous les acomptes de la société.
        """
        records = self or self.search([])
        # Le cache porte les valeurs stockees, precisement celles dont on se
        # mefie : on l'invalide avant de relire les imputations. Puis on passe
        # par `add_to_compute` plutot que d'appeler `_compute_amounts` a la
        # main — seul ce mecanisme replace les champs dans la file de calcul de
        # l'ORM et garantit leur ecriture en base au flush.
        records.invalidate_recordset(
            ['usage_ids', 'amount_used', 'amount_residual', 'state'])
        for nom in ('amount_used', 'amount_residual', 'state'):
            self.env.add_to_compute(records._fields[nom], records)
        records.flush_recordset()
        return True

    # ------------------------------------------------------------ Comptabilité
    def _acompte_account(self):
        self.ensure_one()
        account = self.company_id.pos_acompte_account_id
        if not account:
            raise UserError(_(
                "Compte d'acomptes clients non configuré pour %(c)s. "
                "Renseignez-le dans Point de vente → Configuration → Réglages "
                "(section Acomptes de commande) : compte 419100 « Clients, "
                "avances et acomptes reçus ».", c=self.company_id.name))
        return account

    def _acompte_journal(self, session=None):
        """Journal des écritures d'acompte : celui de la CAISSE concernée.

        Un acompte est un mouvement de la caisse du point de vente : son
        écriture doit se lire dans le journal de cette caisse, avec le reste de
        la session, pas dans un journal séparé. Pour un acompte encaissé
        autrement qu'en espèces (mobile money…), c'est le journal du mode de
        paiement. Le journal configuré sur la société ne sert que de repli."""
        self.ensure_one()
        session = session or self.session_id
        journal = session.cash_journal_id if self.payment_method_id.is_cash_count \
            else self.payment_method_id.journal_id
        journal = journal or session.cash_journal_id \
            or self.company_id.pos_acompte_journal_id
        if not journal:
            journal = self.env['account.journal'].search([
                ('type', '=', 'general'),
                ('company_id', '=', self.company_id.id)], limit=1)
        if not journal:
            raise UserError(_("Aucun journal utilisable pour l'écriture "
                              "d'acompte de %s.", self.company_id.name))
        return journal

    def _treasury_account(self, session=None):
        """Compte de trésorerie débité (crédité au remboursement) selon le mode
        de paiement : compte d'attente du journal pour l'espèces (la ligne de
        caisse a déjà débité la caisse), compte d'encaissements en attente
        sinon."""
        self.ensure_one()
        method = self.payment_method_id
        if method.is_cash_count:
            journal = (session or self.session_id).cash_journal_id \
                or method.journal_id
            account = journal.suspense_account_id
            if not account:
                raise UserError(_(
                    "Le journal de caisse « %s » n'a pas de compte d'attente "
                    "(compte transitoire). Renseignez-le sur le journal.",
                    journal.display_name))
            return account
        account = method.outstanding_account_id \
            or method.journal_id.default_account_id
        if not account:
            raise UserError(_(
                "Le mode de paiement « %s » n'a ni compte d'encaissements en "
                "attente ni compte par défaut sur son journal : impossible de "
                "comptabiliser l'acompte.", method.display_name))
        return account

    def _post_move(self, debit_account, credit_account, amount, label,
                   session=None):
        self.ensure_one()
        journal = self._acompte_journal(session=session)
        line_vals = {
            'name': label,
            'partner_id': self.partner_id.id,
        }
        move = self.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': journal.id,
            'company_id': self.company_id.id,
            'date': fields.Date.context_today(self),
            'ref': label,
            'line_ids': [
                (0, 0, dict(line_vals, account_id=debit_account.id,
                            debit=amount, credit=0.0)),
                (0, 0, dict(line_vals, account_id=credit_account.id,
                            debit=0.0, credit=amount)),
            ],
        })
        move.action_post()
        return move

    def _cash_statement_line(self, amount, label, session=None):
        """Mouvement de caisse de la session (espèces) : le tiroir doit
        contenir cet argent, il doit donc être attendu à la clôture. Le format
        de la référence reprend celui du cash in/out natif (« session-in-motif »)
        pour rester lisible dans le brouillard de caisse."""
        self.ensure_one()
        session = session or self.session_id
        if not session or session.state != 'opened':
            raise UserError(_(
                "Aucune session de caisse ouverte n'est rattachée à cet "
                "acompte : l'entrée / la sortie d'espèces ne peut pas être "
                "enregistrée."))
        journal = session.cash_journal_id
        if not journal:
            raise UserError(_("La session « %s » n'a pas de journal de caisse.",
                              session.display_name))
        direction = 'in' if amount > 0 else 'out'
        return self.env['account.bank.statement.line'].create({
            'journal_id': journal.id,
            'amount': amount,
            'date': fields.Date.context_today(self),
            'payment_ref': "%s-%s-%s" % (session.name, direction, label),
            'pos_session_id': session.id,
            'partner_id': self.partner_id.id,
        })

    def _reconcile_suspense(self, statement_line, move, account):
        """Solde la contrepartie d'attente entre la ligne de caisse et l'OD :
        sans ça, le compte transitoire du journal de caisse resterait à
        reclasser à la main (c'est ce que fait le cash in/out natif).

        Le compte transitoire est souvent créé NON lettrable : dans ce cas rien
        ne peut se solder, ni automatiquement ni manuellement, et les
        mouvements de caisse s'empilent indéfiniment dans l'écran de
        rapprochement. On le rend lettrable au besoin."""
        if not account.reconcile:
            account.sudo().reconcile = True
            _logger.info(
                "Acomptes : compte transitoire %s rendu lettrable (sans quoi "
                "les mouvements de caisse restent à rapprocher).",
                account.display_name)
        lines = (statement_line.move_id.line_ids + move.line_ids).filtered(
            lambda l: l.account_id == account and not l.reconciled)
        if len(lines) == 2 and abs(sum(lines.mapped('balance'))) < 0.01:
            lines.reconcile()

    def _label(self):
        self.ensure_one()
        return _("Acompte %(n)s - %(p)s", n=self.name,
                 p=self.partner_id.display_name)

    def _register_cash_in(self):
        """Encaissement en espèces : l'argent entre dans le tiroir et doit être
        attendu au décompte de la session. AUCUNE écriture comptable ici — la
        contrepartie 419100 est passée à la clôture, avec les autres écritures
        de la session."""
        self.ensure_one()
        if not self.payment_method_id.is_cash_count:
            return False
        statement_line = self._cash_statement_line(self.amount, self._label())
        self.statement_line_id = statement_line.id
        return statement_line

    def _post_deposit_move(self):
        """Écriture de l'encaissement, passée à la CLÔTURE de la session :
        trésorerie au débit, avances clients au crédit.

        En droits caissier : la comptabilisation passe en sudo, comme les
        écritures de clôture de session du POS natif."""
        self.ensure_one()
        self = self.sudo()
        if self.move_id:
            return self.move_id
        credit_account = self._acompte_account()
        debit_account = self._treasury_account()
        move = self._post_move(debit_account, credit_account, self.amount,
                               self._label())
        self.move_id = move.id
        if self.statement_line_id:
            self._reconcile_suspense(self.statement_line_id, move,
                                     debit_account)
        return move

    # -------------------------------------------------------------- Création
    @api.model
    def create_from_pos(self, vals):
        """Appelé depuis la caisse : crée l'acompte et comptabilise
        l'encaissement. Renvoie les données du reçu à imprimer."""
        session = self.env['pos.session'].browse(vals.get('session_id'))
        if not session.exists() or session.state != 'opened':
            raise UserError(_("Session de caisse invalide ou fermée."))
        partner = self.env['res.partner'].browse(vals.get('partner_id'))
        if not partner.exists():
            raise UserError(_("Sélectionnez le client de la commande."))
        method = self.env['pos.payment.method'].browse(
            vals.get('payment_method_id'))
        if not method.exists() or method not in session.config_id.payment_method_ids:
            raise UserError(_("Mode de paiement invalide pour ce point de vente."))
        if method.is_acompte:
            raise UserError(_(
                "Le mode de paiement « %s » sert à IMPUTER un acompte sur une "
                "vente : il ne peut pas servir à en encaisser un.",
                method.display_name))
        amount = float(vals.get('amount') or 0.0)
        if amount <= 0:
            raise UserError(_("Le montant de l'acompte doit être positif."))
        acompte = self.create({
            'partner_id': partner.id,
            'amount': amount,
            'payment_method_id': method.id,
            'session_id': session.id,
            'user_id': self.env.user.id,
            'note': vals.get('note') or False,
            'date_pickup': vals.get('date_pickup') or False,
            'company_id': session.config_id.company_id.id or self.env.company.id,
        })
        acompte.sudo()._register_cash_in()
        acompte.message_post(body=_(
            "Acompte de %(a)s encaissé en %(m)s par %(u)s. L'écriture "
            "comptable sera passée à la clôture de la session.",
            a=acompte.amount, m=method.display_name, u=self.env.user.name))
        return acompte._receipt_data()

    def _receipt_data(self):
        self.ensure_one()
        return {
            'id': self.id,
            'name': self.name,
            'amount': self.amount,
            'partner_name': self.partner_id.display_name,
            'partner_phone': self.partner_id.phone or self.partner_id.mobile or '',
            'payment_method': self.payment_method_id.display_name,
            'note': self.note or '',
            'date_pickup': self.date_pickup and
            fields.Date.to_string(self.date_pickup) or '',
        }

    # ------------------------------------------------------- Consultation POS
    @api.model
    def get_partner_acomptes(self, partner_id, refund=False):
        """Acomptes d'un client pour l'écran de paiement : ceux qui ont un
        solde disponible (ou, pour un remboursement de vente, ceux déjà
        imputés que l'on peut recréditer)."""
        domain = [('partner_id', '=', partner_id),
                  ('company_id', '=', self.env.company.id)]
        domain += [('amount_used', '>', 0)] if refund else \
            [('state', '=', 'open'), ('amount_residual', '>', 0)]
        return [{
            'id': acompte.id,
            'name': acompte.name,
            'amount': acompte.amount,
            'residual': acompte.amount_residual,
            'used': acompte.amount_used,
            'note': acompte.note or '',
            'date': fields.Date.to_string(acompte.date.date())
            if acompte.date else '',
            'date_pickup': acompte.date_pickup and
            fields.Date.to_string(acompte.date_pickup) or '',
        } for acompte in self.search(domain, order='date asc')]

    # ----------------------------------------------------------- Remboursement
    def action_open_refund(self):
        self.ensure_one()
        if self.amount_residual <= 0:
            raise UserError(_("Cet acompte n'a plus de solde à rembourser."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Rembourser l'acompte"),
            'res_model': 'pos.acompte.refund',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_acompte_id': self.id},
        }

    def _refund_label(self):
        self.ensure_one()
        return _("Remboursement acompte %(n)s - %(p)s", n=self.name,
                 p=self.partner_id.display_name)

    def _refund(self, reason, session=None):
        """Rembourse le SOLDE de l'acompte : sortie de caisse immédiate
        (l'argent quitte le tiroir, il ne doit plus être attendu au décompte).
        L'écriture qui solde le compte d'avances est passée à la clôture."""
        self.ensure_one()
        self = self.sudo()
        amount = self.amount_residual
        if amount <= 0:
            raise UserError(_("Cet acompte n'a plus de solde à rembourser."))
        session = session or self.session_id
        statement_line = False
        if self.payment_method_id.is_cash_count:
            statement_line = self._cash_statement_line(
                -amount, self._refund_label(), session=session)
        self.write({
            'amount_refunded': (self.amount_refunded or 0.0) + amount,
            'refund_reason': reason or False,
            'refund_date': fields.Datetime.now(),
            'refund_session_id': session.id if session else False,
            'refund_statement_line_id':
                statement_line.id if statement_line else False,
        })
        self.message_post(body=_(
            "Acompte remboursé (%(a)s) par %(u)s. Motif : %(r)s. L'écriture "
            "sera passée à la clôture de la session.",
            a=amount, u=self.env.user.name, r=reason or _("non précisé")))
        return statement_line

    def _post_refund_move(self):
        """Écriture du remboursement, passée à la CLÔTURE : avances clients au
        débit, trésorerie au crédit."""
        self.ensure_one()
        self = self.sudo()
        amount = (self.amount_refunded or 0.0) - (self.refund_amount_posted or 0.0)
        if amount <= 0:
            return self.env['account.move']
        session = self.refund_session_id or self.session_id
        debit_account = self._acompte_account()
        credit_account = self._treasury_account(session=session)
        move = self._post_move(debit_account, credit_account, amount,
                               self._refund_label(), session=session)
        self.write({
            'refund_move_id': move.id,
            'refund_amount_posted': (self.refund_amount_posted or 0.0) + amount,
        })
        if self.refund_statement_line_id:
            self._reconcile_suspense(self.refund_statement_line_id, move,
                                     credit_account)
        return move

    # ------------------------------------------------------- Remise en cours
    def action_open_reset(self):
        self.ensure_one()
        if self.state == 'open' and not self.amount_used \
                and not self.amount_refunded:
            raise UserError(_(
                "L'acompte %s est deja en cours, avec la totalite de son "
                "solde disponible.", self.name))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Remettre l'acompte en cours"),
            'res_model': 'pos.acompte.reset',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_acompte_id': self.id},
        }

    def _blocking_orders(self):
        """Ventes encore en place qui consomment cet acompte.

        Une imputation n'a pas d'ecriture propre : la contrepartie est passee
        a la cloture de session avec les ecritures de la vente (debit 419100 /
        credit 411). Rendre le solde disponible sans annuler la vente laisserait
        donc le client re-imputer un argent deja consomme — le 419100
        deviendrait debiteur du meme montant. La vente doit etre annulee ou
        remboursee d'abord."""
        self.ensure_one()
        return self.usage_ids.filtered(
            lambda u: u.amount > 0 and u.order_id and u.order_id.exists()
        ).mapped('order_id')

    def _reset_to_open(self, reason, force=False):
        """Ramene l'acompte a son etat initial : solde entierement disponible.

        L'ecriture d'ENCAISSEMENT est conservee — l'argent a bien ete recu,
        c'est elle qui fonde le solde. Seule l'ecriture de REMBOURSEMENT est
        extournee, puisque c'est elle qui a fait sortir l'acompte de l'etat
        « en cours »."""
        self.ensure_one()
        self = self.sudo()
        if not reason:
            raise UserError(_("Indiquez le motif de la remise en cours."))

        orders = self._blocking_orders()
        if orders and not force:
            raise UserError(_(
                "L'acompte %(n)s est impute sur %(v)s. Annulez ou remboursez "
                "cette ou ces ventes avant de le remettre en cours : sans "
                "cela, le client pourrait imputer une seconde fois un argent "
                "deja consomme.", n=self.name,
                v=", ".join(orders.mapped('name'))))

        detail = []
        if self.amount_used:
            detail.append(_("imputations annulees : %s", self.amount_used))

        # Extourne du remboursement. `_reverse_moves(cancel=True)` lettre
        # l'extourne avec l'ecriture d'origine : les deux se neutralisent au
        # compte d'avances sans rien laisser a rapprocher.
        reversal = self.env['account.move']
        if self.refund_move_id and self.refund_move_id.state == 'posted':
            reversal = self.refund_move_id._reverse_moves(
                [{'ref': _("Extourne %s", self.refund_move_id.name),
                  'date': fields.Date.context_today(self)}], cancel=True)
            detail.append(_("ecriture de remboursement extournee : %s",
                            self.refund_move_id.name))
        elif self.refund_move_id:
            self.refund_move_id.button_draft()
            self.refund_move_id.button_cancel()
            detail.append(_("ecriture de remboursement annulee : %s",
                            self.refund_move_id.name))

        montant_rembourse = self.amount_refunded or 0.0
        if montant_rembourse:
            detail.append(_("remboursement annule : %s", montant_rembourse))

        # La sortie de caisse n'est PAS annulee : l'argent est physiquement
        # sorti du tiroir le jour du remboursement, et la session concernee est
        # le plus souvent cloturee. C'est une entree d'especes qu'il faut
        # enregistrer quand le client rend l'argent — un geste de caisse, pas
        # une correction de base.
        rendu_especes = bool(self.refund_statement_line_id)

        self.usage_ids.unlink()
        self.write({
            'amount_refunded': 0.0,
            'refund_amount_posted': 0.0,
            'refund_reason': False,
            'refund_date': False,
            'refund_move_id': False,
            'refund_session_id': False,
            'refund_statement_line_id': False,
        })
        self.action_recompute_amounts()

        corps = _("Acompte remis en cours par %(u)s. Motif : %(r)s.",
                  u=self.env.user.name, r=reason)
        if detail:
            corps += "<ul><li>" + "</li><li>".join(detail) + "</li></ul>"
        if orders:
            corps += _(
                "<p><b>Forcé malgré les ventes %(v)s.</b> La contrepartie de "
                "ces imputations reste passee en comptabilite : verifiez le "
                "compte d'avances clients (419100) de %(c)s.</p>",
                v=", ".join(orders.mapped('name')),
                c=self.partner_id.display_name)
        if rendu_especes:
            corps += _(
                "<p><b>Especes.</b> La sortie de caisse du remboursement n'est "
                "pas annulee : l'argent est sorti du tiroir. Enregistrez une "
                "entree d'especes de %(m)s quand le client rend la somme.</p>",
                m=montant_rembourse)
        self.message_post(body=corps)
        return reversal

    def action_print_receipt(self):
        self.ensure_one()
        return self.env.ref(
            'pos_acompte.action_report_pos_acompte').report_action(self)


class PosAcompteUsage(models.Model):
    _name = 'pos.acompte.usage'
    _description = "Imputation d'un acompte sur une vente"
    _order = 'id desc'

    acompte_id = fields.Many2one('pos.acompte', string="Acompte", required=True,
                                 ondelete='cascade', index=True)
    payment_id = fields.Many2one('pos.payment', string="Paiement",
                                 ondelete='cascade')
    order_id = fields.Many2one('pos.order', string="Commande",
                               ondelete='cascade')
    amount = fields.Monetary(string="Montant imputé", required=True)
    date = fields.Datetime(string="Date",
                           default=lambda self: fields.Datetime.now())
    company_id = fields.Many2one(related='acompte_id.company_id', store=True)
    currency_id = fields.Many2one(related='acompte_id.currency_id')
