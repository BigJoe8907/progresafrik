# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class AccountPaymentRegister(models.TransientModel):
    """Retenue à la source (AIB, TVATE, PRNR, RIRF) intégrée au
    paiement : retenue opérée sur un fournisseur (paiement sortant) ou
    subie de la part d'un client (encaissement).

    Principe : le montant saisi dans le wizard est la part de facture
    que l'on règle (TTC, comme le résiduel proposé par Odoo). Le
    module en déduit la retenue correspondante (taxe « Taxe retenue »
    de la facture) :

    * règlement intégral : tout le restant à prélever de la facture ;
    * règlement partiel : restant × (montant réglé / résiduel).

    Le paiement créé décaisse le net (part réglée − retenue) et porte
    une ligne de « write-off » sur le compte « Retenue à reverser » de
    la taxe, de sorte que la facture soit apurée de la part réglée. Une
    ligne ``edi.aib.withholding`` est enregistrée pour chaque facture,
    ce qui met à jour le restant à prélever et alimente l'annexe EDI
    de la catégorie de la taxe, au mois du paiement.
    """
    _inherit = 'account.payment.register'

    aib_to_process_count = fields.Integer(
        string="Sources avec retenue à prélever",
        compute='_compute_aib_info')
    aib_total_amount = fields.Monetary(
        string="Retenue prélevée sur ce paiement",
        compute='_compute_aib_info',
        currency_field='currency_id')
    aib_remaining_after = fields.Monetary(
        string="Retenue restante après ce paiement",
        compute='_compute_aib_info',
        currency_field='currency_id',
        help="Retenue qui restera à prélever sur les factures sélectionnées "
             "après ce paiement (non nul en cas de paiement partiel).")
    aib_net_amount = fields.Monetary(
        string="Montant net du paiement",
        compute='_compute_aib_info',
        currency_field='currency_id',
        help="Montant réellement décaissé (achat) ou encaissé (vente) : "
             "part réglée moins la retenue à la source.")
    aib_withholding_mode = fields.Selection(
        selection=[
            ('prorata', "Au prorata du montant réglé"),
            ('total', "Totalité du restant à prélever"),
            ('none', "Aucune retenue sur ce paiement"),
        ],
        string="Retenue à la source",
        compute='_compute_aib_withholding_mode',
        store=True, readonly=False,
        help="Prorata : la retenue suit la part de facture réglée "
             "(paiement partiel = retenue partielle).\n"
             "Totalité : tout le restant à prélever est retenu sur ce "
             "paiement, même s'il est partiel (le net décaissé est réduit "
             "d'autant).\n"
             "Aucune : rien n'est retenu maintenant ; le restant à "
             "prélever reste dû et pourra être retenu sur un paiement "
             "ultérieur ou par OD manuelle.\n"
             "Côté ventes, la retenue est celle que le client a opérée "
             "sur son règlement : vous encaissez le net, la part retenue "
             "est portée au compte de retenue subie de la taxe.")
    process_aib_withholding = fields.Boolean(
        string="Retenue prélevée sur ce paiement",
        compute='_compute_process_aib',
        help="Vrai dès que le mode de retenue n'est pas « Aucune ».")
    aib_exceeds_payment = fields.Boolean(
        string="Retenue supérieure au montant réglé",
        compute='_compute_aib_info')
    aib_net_due = fields.Monetary(
        string="Net à payer",
        compute='_compute_aib_info',
        currency_field='currency_id',
        help="Montant qui solderait entièrement les factures "
             "sélectionnées : résiduel moins les retenues restant à "
             "prélever (ou résiduel complet si aucune retenue n'est "
             "prélevée sur ce paiement).")
    aib_net_paid = fields.Monetary(
        string="Net payé",
        compute='_compute_aib_net_paid',
        store=True, readonly=False,
        currency_field='currency_id',
        help="Montant réellement versé : encaissé du client ou décaissé "
             "au fournisseur. Modifiable : si le tiers verse moins que le "
             "net à payer, la part de facture réglée et la retenue sont "
             "recalculées selon le mode choisi et la différence reste due "
             "sur la facture.")
    aib_balance_after = fields.Monetary(
        string="Reste dû après ce paiement",
        compute='_compute_aib_info',
        currency_field='currency_id',
        help="Résiduel des factures après ce paiement (part non réglée, "
             "retenues restantes comprises).")

    # ------------------------------------------------------------------
    # Sources AIB éligibles et plan de retenue
    # ------------------------------------------------------------------
    def _aib_bill_filter(self, move):
        return (move.move_type in ('in_invoice', 'in_refund', 'out_invoice', 'out_refund')
                and move.withholding_tax_ids
                and not (move.currency_id or move.company_id.currency_id
                         ).is_zero(move.aib_remaining_amount))

    def _aib_pending_bills(self):
        """Factures fournisseurs de la sélection (ou du lot courant,
        via le contexte ``aib_batch_line_ids``) qui ont une taxe
        retenue et un AIB restant à prélever."""
        self.ensure_one()
        batch_line_ids = self.env.context.get('aib_batch_line_ids')
        lines = self.line_ids
        if batch_line_ids:
            lines = lines.filtered(lambda l: l.id in batch_line_ids) \
                or self.env['account.move.line'].browse(batch_line_ids)
        return lines.move_id.filtered(self._aib_bill_filter)

    def _aib_edit_ratio(self):
        """Fraction du résiduel réglée par ce paiement en mode édition
        (``None`` = retenue de la totalité du restant : règlement
        intégral, mode « Totalité », ou mode lot)."""
        self.ensure_one()
        if self.env.context.get('aib_batch_line_ids'):
            return None
        if self.aib_withholding_mode == 'total':
            return None
        total = self.source_amount_currency or 0.0
        if not self.can_edit_wizard or total <= 0:
            return None
        amount = self.amount or 0.0
        if self.currency_id.compare_amounts(amount, total) >= 0:
            return None
        return max(0.0, amount / total)

    def _aib_bill_plan(self, bills, ratio=None):
        """Plan de retenue : un dict par (facture, taxe retenue) avec le
        montant retenu, la base HT et la part de facture réglée par ce
        paiement. Une facture portant plusieurs taxes retenues produit
        plusieurs entrées."""
        plan = []
        for bill in bills:
            residual = abs(bill.amount_residual)
            paid = residual if ratio is None else residual * ratio
            items, paid = bill._aib_split_by_tax(paid, residual)
            for item in items:
                plan.append({
                    'move': bill,
                    'tax': item['tax'],
                    'account': bill._aib_withholding_account(item['tax']),
                    'aib': item['amount'],
                    'base': item['base'],
                    'paid': paid,
                })
        return plan

    def _aib_payment_context(self):
        """Construit le contexte AIB du paiement courant. Hook pensé
        pour les modules d'extension qui ajoutent d'autres sources
        (notes de frais, etc.) : ils appellent super() puis enrichissent
        ``sources_extra``, ``total_amount`` et ``accounts``.

        Renvoie un dict avec :
        - ``sources_bills`` : factures fournisseurs concernées
        - ``plan`` : liste de dicts (move, tax, account, aib, base, paid)
        - ``sources_extra`` : records additionnels (autres modèles)
        - ``total_amount`` : montant total d'AIB retenu sur ce paiement
        - ``accounts`` : set des comptes « AIB à reverser » impliqués
        """
        self.ensure_one()
        bills = self._aib_pending_bills()
        if self.aib_withholding_mode == 'none':
            plan = []
        else:
            plan = self._aib_bill_plan(bills, self._aib_edit_ratio())
        accounts = {p['account'] for p in plan}
        accounts.discard(False)
        accounts.discard(self.env['account.account'])
        return {
            'sources_bills': bills,
            'plan': plan,
            'sources_extra': [],
            'total_amount': sum(p['aib'] for p in plan),
            'accounts': accounts,
        }

    # ------------------------------------------------------------------
    # Calculs d'information
    # ------------------------------------------------------------------
    @api.depends('line_ids', 'amount', 'can_edit_wizard',
                 'source_amount_currency', 'aib_withholding_mode')
    def _compute_aib_info(self):
        for wiz in self:
            ctx = wiz._aib_payment_context()
            wiz.aib_to_process_count = (len(ctx['sources_bills'])
                                        + len(ctx['sources_extra']))
            wiz.aib_total_amount = ctx['total_amount']
            wiz.aib_net_amount = max(0.0, (wiz.amount or 0.0)
                                     - ctx['total_amount'])
            wiz.aib_exceeds_payment = bool(
                ctx['total_amount']
                and wiz.currency_id
                and wiz.currency_id.compare_amounts(
                    ctx['total_amount'], wiz.amount or 0.0) > 0)
            remaining_before = sum(
                b.aib_remaining_amount for b in ctx['sources_bills'])
            wiz.aib_remaining_after = max(
                0.0, remaining_before - sum(p['aib'] for p in ctx['plan']))
            source = wiz.source_amount_currency or 0.0
            withheld_now = 0.0 if wiz.aib_withholding_mode == 'none' \
                else remaining_before
            wiz.aib_net_due = max(0.0, source - withheld_now)
            wiz.aib_balance_after = max(0.0, source - (wiz.amount or 0.0))

    @api.depends('amount', 'aib_withholding_mode', 'line_ids',
                 'source_amount_currency', 'can_edit_wizard')
    def _compute_aib_net_paid(self):
        """Par défaut, net payé = part réglée − retenue de ce paiement."""
        for wiz in self:
            ctx = wiz._aib_payment_context()
            wiz.aib_net_paid = max(
                0.0, (wiz.amount or 0.0) - ctx['total_amount'])

    def _aib_amount_from_net(self, net):
        """Part de facture réglée correspondant à un net versé.

        - Aucune retenue : part = net.
        - Totalité : part = net + retenues restantes.
        - Prorata : la retenue suit la part réglée, donc
          part = net / (1 − retenues restantes / résiduel).
        Si le net couvre le net à payer, la totalité des retenues est
        prélevée (part = net + retenues restantes)."""
        self.ensure_one()
        currency = self.currency_id
        remaining = sum(b.aib_remaining_amount
                        for b in self._aib_pending_bills())
        source = self.source_amount_currency or 0.0
        net = max(0.0, net or 0.0)
        mode = self.aib_withholding_mode
        if mode == 'none' or currency.is_zero(remaining) or source <= 0:
            return currency.round(net)
        if mode == 'total' or currency.compare_amounts(
                net, source - remaining) >= 0:
            return currency.round(net + remaining)
        rate = remaining / source
        if rate >= 1.0:
            return currency.round(net + remaining)
        return currency.round(net / (1.0 - rate))

    @api.onchange('aib_net_paid')
    def _onchange_aib_net_paid(self):
        """Saisie du net payé : recalcule la part de facture réglée (et
        donc la retenue et le reste dû)."""
        for wiz in self:
            if not wiz.can_edit_wizard or not wiz.aib_to_process_count:
                continue
            ctx = wiz._aib_payment_context()
            current_net = (wiz.amount or 0.0) - ctx['total_amount']
            if wiz.currency_id.compare_amounts(
                    current_net, wiz.aib_net_paid or 0.0) == 0:
                continue
            wiz.amount = wiz._aib_amount_from_net(wiz.aib_net_paid)

    def _aib_use_net_paid(self):
        """Le net payé saisi fait foi pour le montant versé (mode
        édition, factures avec retenue)."""
        self.ensure_one()
        return bool(self.can_edit_wizard and self.aib_to_process_count
                    and not self.env.context.get('aib_batch_line_ids'))

    def _aib_sync_amount_from_net(self):
        """Avant création du paiement : si le net payé a été saisi sans
        que la part réglée ait été recalculée (création par code,
        onchange non déclenché), on la recalcule ici."""
        self.ensure_one()
        if not self._aib_use_net_paid():
            return
        typed_net = self.aib_net_paid or 0.0
        ctx = self._aib_payment_context()
        current_net = (self.amount or 0.0) - ctx['total_amount']
        if self.currency_id.compare_amounts(current_net, typed_net) == 0:
            return
        self.amount = self._aib_amount_from_net(typed_net)
        # Le recalcul du net à partir de la nouvelle part peut différer
        # d'un arrondi : le net saisi fait foi.
        self.aib_net_paid = typed_net

    @api.depends('line_ids')
    def _compute_aib_withholding_mode(self):
        """Mode par défaut : prorata dès qu'une facture de la sélection
        a une retenue à prélever, sinon aucune. Le choix de
        l'utilisateur est conservé (champ éditable)."""
        for wiz in self:
            if wiz.aib_withholding_mode:
                continue
            wiz.aib_withholding_mode = (
                'prorata' if wiz._aib_pending_bills() else 'none')

    @api.depends('aib_withholding_mode')
    def _compute_process_aib(self):
        for wiz in self:
            wiz.process_aib_withholding = bool(
                wiz.aib_withholding_mode
                and wiz.aib_withholding_mode != 'none')

    # ------------------------------------------------------------------
    # Injection de la retenue dans les valeurs du paiement
    # ------------------------------------------------------------------
    def _aib_write_off_vals(self, ctx, partner_id, currency, payment_type,
                            date):
        """Lignes de write-off du paiement : une par compte de retenue
        (plusieurs taxes retenues = plusieurs comptes possibles)."""
        total = ctx['total_amount']
        if currency.is_zero(total):
            return []
        missing = [p['tax'].name for p in ctx.get('plan', [])
                   if not p['account']]
        if missing:
            raise UserError(_(
                "Aucun compte de retenue n'est configuré pour : %s "
                "(« à reverser » pour les achats, « subie » pour les "
                "ventes). Renseignez-le sur la fiche taxe, onglet "
                "Fichier EDI.") % ', '.join(sorted(set(missing))))
        by_account = {}
        for p in ctx.get('plan', []):
            entry = by_account.setdefault(
                p['account'], {'amount': 0.0, 'taxes': set()})
            entry['amount'] += p['aib']
            entry['taxes'].add(p['tax'].name)
        # Sources additionnelles (modules d'extension, ex. notes de
        # frais) : montant hors plan, imputé sur leur compte s'il est
        # unique.
        extra = total - sum(p['aib'] for p in ctx.get('plan', []))
        if not currency.is_zero(extra):
            accounts = set(ctx.get('accounts') or [])
            if len(accounts) != 1:
                raise UserError(_(
                    "Impossible de déterminer le compte de retenue des "
                    "sources additionnelles de ce paiement. Traitez-les "
                    "en paiements séparés."))
            account = next(iter(accounts))
            entry = by_account.setdefault(
                account, {'amount': 0.0, 'taxes': set()})
            entry['amount'] += extra
        vals_list = []
        for account, entry in by_account.items():
            amount = currency.round(entry['amount'])
            if currency.is_zero(amount):
                continue
            amount_currency = amount if payment_type == 'inbound' else -amount
            balance = currency._convert(
                amount_currency, self.company_id.currency_id,
                self.company_id, date)
            vals_list.append({
                'name': _("Retenue à la source au paiement (%s)")
                % ', '.join(sorted(entry['taxes'])),
                'account_id': account.id,
                'partner_id': partner_id,
                'currency_id': currency.id,
                'amount_currency': amount_currency,
                'balance': balance,
            })
        return vals_list

    def _aib_apply_to_payment_vals(self, payment_vals, ctx):
        currency = self.env['res.currency'].browse(
            payment_vals.get('currency_id')) or self.currency_id
        date = payment_vals.get('date') or self.payment_date \
            or fields.Date.context_today(self)
        write_offs = self._aib_write_off_vals(
            ctx, payment_vals.get('partner_id') or self.partner_id.id,
            currency, payment_vals.get('payment_type') or self.payment_type,
            date)
        if not write_offs:
            return payment_vals
        amount = payment_vals.get('amount') or 0.0
        if currency.compare_amounts(ctx['total_amount'], amount) > 0:
            raise UserError(_(
                "La retenue à la source (%(w)s) dépasse le montant réglé "
                "(%(a)s) : le net à décaisser serait négatif. Augmentez le "
                "montant du paiement, ou choisissez le mode « Au prorata » "
                "ou « Aucune retenue sur ce paiement ».",
                w=ctx['total_amount'], a=amount))
        payment_vals['amount'] = currency.round(amount - ctx['total_amount'])
        payment_vals.setdefault('write_off_line_vals', [])
        payment_vals['write_off_line_vals'] = list(
            payment_vals['write_off_line_vals']) + write_offs
        return payment_vals

    def _create_payment_vals_from_wizard(self, batch_result):
        payment_vals = super()._create_payment_vals_from_wizard(batch_result)
        if self.process_aib_withholding:
            ctx = self._aib_payment_context()
            payment_vals = self._aib_apply_to_payment_vals(payment_vals, ctx)
            if self._aib_use_net_paid() and payment_vals.get(
                    'write_off_line_vals'):
                currency = self.env['res.currency'].browse(
                    payment_vals.get('currency_id')) or self.currency_id
                if currency.compare_amounts(self.aib_net_paid or 0.0,
                                            0.0) <= 0:
                    raise UserError(_(
                        "Saisissez le net payé (montant réellement versé)."))
                # Le montant versé est exactement le net payé saisi ;
                # la part de facture apurée = net + retenues.
                payment_vals['amount'] = currency.round(self.aib_net_paid)
        return payment_vals

    def _create_payment_vals_from_batch(self, batch_result):
        payment_vals = super()._create_payment_vals_from_batch(batch_result)
        if self.process_aib_withholding:
            lines = batch_result.get('lines')
            ctx = self.with_context(
                aib_batch_line_ids=lines.ids if lines else []
            )._aib_payment_context()
            # En mode lot, les sources additionnelles (notes de frais)
            # ne sont pas réparties : elles ne concernent que le mode
            # édition (paiement unique).
            ctx['sources_extra'] = []
            ctx['total_amount'] = sum(p['aib'] for p in ctx['plan'])
            payment_vals = self._aib_apply_to_payment_vals(payment_vals, ctx)
        return payment_vals

    # ------------------------------------------------------------------
    # Création des paiements et enregistrement des retenues
    # ------------------------------------------------------------------
    def _aib_is_edit_mode(self):
        self.ensure_one()
        try:
            batches = self._get_batches()
        except Exception:
            return True
        return self.can_edit_wizard and (len(batches) == 1
                                         or self.group_payment)

    @api.model
    def _aib_find_payment(self, payments, move):
        for payment in payments:
            bills = getattr(payment, 'reconciled_bill_ids', None)
            if bills is not None and move in bills:
                return payment
        return payments[:1]

    def _create_payments(self):
        if self.aib_to_process_count and self._aib_is_edit_mode():
            self._aib_sync_amount_from_net()
        aib_ctx = None
        if self.process_aib_withholding and self.aib_to_process_count:
            if self._aib_is_edit_mode():
                aib_ctx = self._aib_payment_context()
            else:
                # Un paiement par facture : chaque facture est réglée
                # en totalité, la retenue est donc l'AIB restant.
                aib_ctx = self.with_context(
                    aib_batch_line_ids=self.line_ids.ids
                )._aib_payment_context()
            if not (aib_ctx['plan'] or aib_ctx['sources_extra']):
                aib_ctx = None

        payment_date = self.payment_date or fields.Date.context_today(self)
        payments = super()._create_payments()

        if aib_ctx:
            for item in aib_ctx['plan']:
                payment = self._aib_find_payment(payments, item['move'])
                entry = payment.move_id if payment and \
                    'move_id' in payment._fields else None
                item['move']._aib_register_withholding(
                    amount=item['aib'], base=item['base'],
                    date=payment_date, entry_move=entry, payment=payment,
                    origin='payment', paid_amount=item['paid'],
                    tax=item['tax'])

            # Sources additionnelles (notes de frais...) : traitées en
            # totalité, comme auparavant.
            if aib_ctx['sources_extra']:
                payment = payments[:1]
                entry = payment.move_id if payment and \
                    'move_id' in payment._fields else None
                for src in aib_ctx['sources_extra']:
                    src.write({
                        'aib_payment_processed': True,
                        'aib_payment_date': payment_date,
                        'aib_payment_entry_id': entry.id if entry else False,
                    })
        return payments
