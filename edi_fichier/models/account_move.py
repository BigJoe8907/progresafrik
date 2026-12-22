# -*- coding: utf-8 -*-
from markupsafe import Markup, escape

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .edi_constants import PAYMENT_WITHHOLDING_CATEGORIES

# Domaine du champ « Taxes retenues » : toutes les catégories de retenue
# à la source prélevées au règlement (AIB, TVATE, PRNR, RIRF).
WITHHOLDING_TAX_DOMAIN = (
    "[('edi_tax_category', 'in', %s), ('company_id', '=', company_id)]"
    % list(PAYMENT_WITHHOLDING_CATEGORIES)
)


class AccountMove(models.Model):
    _inherit = 'account.move'

    withholding_tax_ids = fields.Many2many(
        'account.tax',
        'account_move_edi_withholding_tax_rel', 'move_id', 'tax_id',
        string="Taxes retenues",
        copy=False,
        domain=WITHHOLDING_TAX_DOMAIN,
        help="Taxes de retenue à la source appliquées au règlement de "
             "cette facture. Plusieurs retenues peuvent se cumuler (par "
             "exemple AIB et retenue de TVA) : chacune est calculée sur la "
             "base de la retenue (HT) à son propre taux, suivie séparément "
             "(déjà retenu / restant à prélever), imputée sur son propre "
             "compte et déclarée dans l'annexe EDI de sa catégorie.\n"
             "Facture fournisseur : vous retenez au paiement. Facture "
             "client : le client retient sur son règlement et la part "
             "retenue est portée sur le compte de retenue subie de chaque "
             "taxe. Laissez vide si aucune retenue ne s'applique.")

    # Compatibilité : première taxe retenue. En écriture, remplace la
    # liste des taxes retenues par cette seule taxe.
    aib_payment_tax_id = fields.Many2one(
        'account.tax', string="Taxe retenue (principale)",
        compute='_compute_aib_payment_tax_id',
        inverse='_inverse_aib_payment_tax_id')

    apply_aib_withholding = fields.Boolean(
        string="Retenue à la source appliquée",
        compute='_compute_apply_aib_withholding', store=True,
        help="Vrai dès qu'au moins une taxe retenue est renseignée.")

    aib_withholding_required = fields.Boolean(
        string="Retenue obligatoire",
        compute='_compute_aib_withholding_base',
        help="Vrai lorsqu'au moins une ligne de la facture est imputée à "
             "un compte marqué « Appliquer une retenue à la source » : au "
             "moins une taxe retenue doit alors être renseignée.")
    aib_withholding_base = fields.Monetary(
        string="Base de la retenue (HT)",
        compute='_compute_aib_withholding_base',
        currency_field='currency_id',
        help="Somme HT des lignes imputées à un compte marqué « Appliquer "
             "une retenue à la source ». S'il n'y en a aucune, la retenue "
             "porte sur la totalité du HT de la facture.")
    aib_payment_amount = fields.Monetary(
        string="Retenue totale à prélever",
        compute='_compute_aib_payment_amount',
        currency_field='currency_id',
        help="Somme, pour chaque taxe retenue, de la base (HT) × son taux.")

    aib_withholding_ids = fields.One2many(
        'edi.aib.withholding', 'move_id', string="Retenues à la source",
        copy=False)
    aib_withholding_count = fields.Integer(
        string="Nombre de retenues", compute='_compute_aib_amounts')
    aib_withheld_amount = fields.Monetary(
        string="Déjà retenu", compute='_compute_aib_amounts',
        currency_field='currency_id',
        help="Somme des retenues déjà prélevées, toutes taxes confondues.")
    aib_remaining_amount = fields.Monetary(
        string="Restant à prélever", compute='_compute_aib_amounts',
        currency_field='currency_id',
        help="Somme, pour chaque taxe, de la retenue totale moins les "
             "retenues déjà prélevées.")
    aib_withholding_summary = fields.Html(
        string="Détail des retenues", compute='_compute_aib_amounts',
        sanitize=False)

    aib_payment_processed = fields.Boolean(
        string="Retenue à la source soldée",
        compute='_compute_aib_payment_status', store=True, copy=False,
        help="Vrai lorsque la totalité de chaque retenue de la facture a "
             "été prélevée.")
    aib_payment_date = fields.Date(
        string="Date de la dernière retenue",
        compute='_compute_aib_payment_status', store=True, copy=False)
    aib_payment_entry_id = fields.Many2one(
        'account.move',
        string="Écriture de la dernière retenue",
        compute='_compute_aib_payment_status', store=True, copy=False)

    # ------------------------------------------------------------------
    # Champs calculés
    # ------------------------------------------------------------------
    @api.depends('withholding_tax_ids')
    def _compute_aib_payment_tax_id(self):
        for move in self:
            move.aib_payment_tax_id = move.withholding_tax_ids[:1]

    def _inverse_aib_payment_tax_id(self):
        for move in self:
            move.withholding_tax_ids = move.aib_payment_tax_id

    @api.depends('withholding_tax_ids')
    def _compute_apply_aib_withholding(self):
        for move in self:
            move.apply_aib_withholding = bool(move.withholding_tax_ids)

    @api.depends('amount_untaxed', 'move_type',
                 'invoice_line_ids.price_subtotal',
                 'invoice_line_ids.display_type',
                 'invoice_line_ids.account_id',
                 'invoice_line_ids.account_id.edi_withholding_applicable')
    def _compute_aib_withholding_base(self):
        for move in self:
            required = False
            base = abs(move.amount_untaxed)
            if move.is_invoice(include_receipts=False):
                flagged = move.invoice_line_ids.filtered(
                    lambda l: l.display_type == 'product'
                    and l.account_id.edi_withholding_applicable)
                if flagged:
                    required = True
                    base = abs(sum(flagged.mapped('price_subtotal')))
            move.aib_withholding_required = required
            move.aib_withholding_base = base

    @api.depends('aib_withholding_base', 'withholding_tax_ids',
                 'withholding_tax_ids.amount', 'currency_id', 'move_type')
    def _compute_aib_payment_amount(self):
        for move in self:
            if move.currency_id and move.is_invoice(include_receipts=False):
                move.aib_payment_amount = sum(
                    move._aib_tax_total(tax)
                    for tax in move.withholding_tax_ids)
            else:
                move.aib_payment_amount = 0.0

    @api.depends('aib_withholding_ids.amount', 'aib_withholding_ids.tax_id',
                 'aib_withholding_ids.base_amount', 'aib_withholding_base',
                 'withholding_tax_ids', 'withholding_tax_ids.amount',
                 'currency_id')
    def _compute_aib_amounts(self):
        for move in self:
            lines = move.aib_withholding_ids
            move.aib_withholding_count = len(lines)
            move.aib_withheld_amount = sum(lines.mapped('amount'))
            remaining = 0.0
            rows = []
            for tax in move.withholding_tax_ids:
                total = move._aib_tax_total(tax)
                withheld, _base = move._aib_tax_withheld(tax)
                rest, _rest_base = move._aib_tax_remaining(tax)
                remaining += rest
                rows.append((tax, total, withheld, rest))
            move.aib_remaining_amount = remaining
            move.aib_withholding_summary = move._aib_summary_html(rows) \
                if len(rows) > 1 else False

    @api.depends('aib_withholding_ids.amount', 'aib_withholding_ids.date',
                 'aib_withholding_ids.tax_id',
                 'aib_withholding_ids.entry_move_id', 'amount_untaxed',
                 'invoice_line_ids.price_subtotal',
                 'invoice_line_ids.account_id.edi_withholding_applicable',
                 'withholding_tax_ids', 'withholding_tax_ids.amount',
                 'currency_id')
    def _compute_aib_payment_status(self):
        for move in self:
            lines = move.aib_withholding_ids
            currency = move.currency_id or move.company_id.currency_id
            is_done = bool(lines) and bool(move.withholding_tax_ids) and all(
                currency.is_zero(move._aib_tax_remaining(tax)[0])
                for tax in move.withholding_tax_ids)
            last = lines.sorted(key=lambda w: (w.date, w.id))[-1:]
            move.aib_payment_processed = is_done
            move.aib_payment_date = last.date if last else False
            move.aib_payment_entry_id = last.entry_move_id if last else False

    def _aib_summary_html(self, rows):
        """Petit tableau récapitulatif par taxe retenue."""
        self.ensure_one()
        fmt = lambda v: escape(self.currency_id.format(v)) \
            if self.currency_id else escape(str(v))
        body = Markup('').join(
            Markup('<tr><td>%s</td><td class="text-end">%s</td>'
                   '<td class="text-end">%s</td>'
                   '<td class="text-end">%s</td></tr>')
            % (tax.name, fmt(total), fmt(withheld), fmt(rest))
            for tax, total, withheld, rest in rows)
        return Markup(
            '<table class="table table-sm o_main_table mb-0">'
            '<thead><tr><th>%s</th><th class="text-end">%s</th>'
            '<th class="text-end">%s</th><th class="text-end">%s</th>'
            '</tr></thead><tbody>%s</tbody></table>') % (
            _("Taxe"), _("Retenue"), _("Déjà retenu"),
            _("Restant"), body)

    # ------------------------------------------------------------------
    # Contrôles
    # ------------------------------------------------------------------
    def _post(self, soft=True):
        for move in self:
            if move.is_invoice(include_receipts=False) \
                    and move.aib_withholding_required \
                    and not move.withholding_tax_ids:
                accounts = move.invoice_line_ids.filtered(
                    lambda l: l.display_type == 'product'
                    and l.account_id.edi_withholding_applicable
                ).mapped('account_id')
                raise UserError(_(
                    "La facture %(name)s comporte des lignes imputées à "
                    "un compte soumis à retenue à la source (%(accounts)s). "
                    "Renseignez au moins une taxe dans « Taxes retenues » "
                    "(AIB, TVATE, PRNR ou RIRF) avant de la valider.",
                    name=move.name or move.ref or '',
                    accounts=', '.join(accounts.mapped('code'))))
        return super()._post(soft=soft)

    def write(self, vals):
        before = None
        if 'withholding_tax_ids' in vals:
            before = {m.id: m.withholding_tax_ids for m in self}
        res = super().write(vals)
        if before is not None:
            for move in self:
                removed = before[move.id] - move.withholding_tax_ids
                used = move.aib_withholding_ids.mapped('tax_id') & removed
                if used:
                    raise UserError(_(
                        "Impossible de retirer la taxe retenue %(t)s de la "
                        "facture %(n)s : des retenues ont déjà été "
                        "prélevées avec cette taxe. Annulez-les d'abord "
                        "(onglet « Retenues à la source »).",
                        t=', '.join(used.mapped('name')),
                        n=move.name or ''))
        return res

    # ------------------------------------------------------------------
    # Sens de la retenue et compte d'imputation
    # ------------------------------------------------------------------
    def _aib_is_sale(self):
        """Vrai pour une facture / avoir client : c'est le client qui
        retient, la retenue subie est un actif (crédit d'impôt)."""
        self.ensure_one()
        return self.move_type in ('out_invoice', 'out_refund')

    def _aib_withholding_account(self, tax=None):
        """Compte sur lequel une retenue est imputée au règlement :
        « Retenue à reverser » (achats) ou « Retenue subie » (ventes)."""
        self.ensure_one()
        tax = tax or self.withholding_tax_ids[:1]
        if not tax:
            return self.env['account.account']
        return tax.aib_receivable_account_id if self._aib_is_sale() \
            else tax.aib_payable_account_id

    # ------------------------------------------------------------------
    # Montants par taxe
    # ------------------------------------------------------------------
    def _aib_currency(self):
        self.ensure_one()
        return self.currency_id or self.company_id.currency_id

    def _aib_tax_total(self, tax):
        """Retenue totale due pour une taxe : base × taux."""
        self.ensure_one()
        return self._aib_currency().round(
            self.aib_withholding_base * abs(tax.amount) / 100.0)

    def _aib_tax_withheld(self, tax):
        """(montant, base) déjà retenus pour une taxe."""
        self.ensure_one()
        lines = self.aib_withholding_ids.filtered(lambda w: w.tax_id == tax)
        return sum(lines.mapped('amount')), sum(lines.mapped('base_amount'))

    def _aib_tax_remaining(self, tax):
        """(montant, base) restant à prélever pour une taxe."""
        self.ensure_one()
        withheld, withheld_base = self._aib_tax_withheld(tax)
        currency = self._aib_currency()
        amount = currency.round(self._aib_tax_total(tax) - withheld)
        base = self.aib_withholding_base - withheld_base
        return max(0.0, amount), max(0.0, base)

    def _aib_remaining_base(self):
        """Plus grande base HT restant à soumettre à retenue (toutes
        taxes confondues)."""
        self.ensure_one()
        bases = [self._aib_tax_remaining(t)[1]
                 for t in self.withholding_tax_ids]
        return max(bases) if bases else 0.0

    # ------------------------------------------------------------------
    # Prorata et enregistrement des retenues
    # ------------------------------------------------------------------
    def _aib_split_by_tax(self, paid_amount, residual_amount):
        """Répartit le restant de CHAQUE taxe retenue au prorata d'un
        règlement.

        :param paid_amount: part TTC de la facture réglée par ce paiement
            (avant déduction des retenues).
        :param residual_amount: résiduel TTC ouvert avant ce paiement.
        :return: (liste de dicts {tax, amount, base}, part_réglée). Si le
            règlement couvre tout le résiduel, la totalité du restant de
            chaque taxe est retenue (aucun reliquat d'arrondi)."""
        self.ensure_one()
        currency = self._aib_currency()
        full = residual_amount <= 0 or currency.compare_amounts(
            paid_amount, residual_amount) >= 0
        ratio = 1.0 if full else max(0.0, paid_amount) / residual_amount
        items = []
        for tax in self.withholding_tax_ids:
            rest, rest_base = self._aib_tax_remaining(tax)
            if full:
                amount, base = rest, rest_base
            else:
                amount = currency.round(rest * ratio)
                base = currency.round(rest_base * ratio)
            if not currency.is_zero(amount):
                items.append({'tax': tax, 'amount': amount, 'base': base})
        return items, (residual_amount if full else paid_amount)

    def _aib_split(self, paid_amount, residual_amount):
        """Total des retenues d'un règlement : (montant total, base HT
        retenue, part réglée)."""
        self.ensure_one()
        items, paid = self._aib_split_by_tax(paid_amount, residual_amount)
        amount = sum(i['amount'] for i in items)
        base = max([i['base'] for i in items] or [0.0])
        return amount, base, paid

    def _aib_register_withholding(self, amount, base, date, entry_move=None,
                                  payment=None, origin='payment',
                                  paid_amount=0.0, tax=None):
        """Crée une ligne de retenue rattachée à la facture, pour une
        taxe (par défaut la première taxe retenue)."""
        self.ensure_one()
        tax = tax or self.withholding_tax_ids[:1]
        withholding = self.env['edi.aib.withholding'].create({
            'move_id': self.id,
            'tax_id': tax.id,
            'date': date,
            'paid_amount': paid_amount,
            'base_amount': base,
            'amount': amount,
            'entry_move_id': entry_move.id if entry_move else False,
            'payment_id': payment.id if payment else False,
            'origin': origin,
        })
        self.invalidate_recordset(
            ['aib_withholding_ids', 'aib_withheld_amount',
             'aib_remaining_amount', 'aib_withholding_count',
             'aib_withholding_summary'])
        return withholding

    # ------------------------------------------------------------------
    # Annulation
    # ------------------------------------------------------------------
    def action_cancel_aib_payment(self):
        """Annule la dernière retenue de la facture (et, s'il y en a
        plusieurs sur le même paiement, toutes celles de ce paiement :
        annuler le paiement les annule toutes)."""
        self.ensure_one()
        last = self.aib_withholding_ids.sorted(
            key=lambda w: (w.date, w.id))[-1:]
        if not last:
            raise UserError(_(
                "Aucune retenue n'a été prélevée sur cette facture."))
        if last.entry_move_id:
            last = self.aib_withholding_ids.filtered(
                lambda w: w.entry_move_id == last.entry_move_id)
        return last.action_cancel()

    def action_view_aib_withholdings(self):
        self.ensure_one()
        return {
            'name': _("Retenues à la source - %s") % (self.name or ''),
            'type': 'ir.actions.act_window',
            'res_model': 'edi.aib.withholding',
            'view_mode': 'list,form',
            'domain': [('move_id', '=', self.id)],
            'context': {'default_move_id': self.id},
        }

    # ------------------------------------------------------------------
    # Comptabilisation manuelle d'une retenue (OD)
    # ------------------------------------------------------------------
    def _get_last_reconciled_payment_date(self):
        """Date du dernier paiement déjà rapproché avec la facture.
        Sert de défaut au wizard de comptabilisation manuelle pour
        gérer les factures antidatées. Retourne ``False`` si rien n'est
        rapproché."""
        self.ensure_one()
        if not self.is_invoice(include_receipts=False):
            return False
        payable_lines = self.line_ids.filtered(
            lambda l: l.account_id.account_type
                      in ('liability_payable', 'asset_receivable'))
        if not payable_lines:
            return False
        matched_dates = []
        for line in payable_lines:
            for partial in (line.matched_debit_ids
                            | line.matched_credit_ids):
                counter = partial.debit_move_id \
                    if partial.credit_move_id == line \
                    else partial.credit_move_id
                if counter and counter.move_id != self:
                    matched_dates.append(counter.date or counter.move_id.date)
        matched_dates = [d for d in matched_dates if d]
        return max(matched_dates) if matched_dates else False

    def _aib_first_pending_tax(self):
        self.ensure_one()
        currency = self._aib_currency()
        for tax in self.withholding_tax_ids:
            if not currency.is_zero(self._aib_tax_remaining(tax)[0]):
                return tax
        return self.env['account.tax']

    def action_process_aib_payment_manual(self):
        """Ouvre le wizard de comptabilisation manuelle d'une retenue
        (taxe, montant et date à confirmer)."""
        self.ensure_one()
        if not self.is_invoice(include_receipts=False):
            raise UserError(_(
                "Cette action n'est disponible que sur les factures et "
                "avoirs."))
        if not self.withholding_tax_ids:
            raise UserError(_(
                "Aucune taxe retenue n'est renseignée sur cette facture."))
        if not self._aib_first_pending_tax():
            raise UserError(_(
                "La totalité des retenues de cette facture a déjà été "
                "prélevée."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Comptabiliser la retenue à la source"),
            'res_model': 'aib.manual.process.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_invoice_id': self.id},
        }

    def _process_aib_payment_manual(self, aib_date=None, amount=None,
                                    tax=None):
        """Comptabilise une retenue par OD, pour une facture dont le
        paiement a été enregistré séparément.

        :param aib_date: date de l'OD et de la retenue (mois EDI).
        :param amount: montant à retenir ; par défaut tout le restant de
            la taxe. Un montant partiel est admis : la base HT
            correspondante est calculée au prorata.
        :param tax: taxe retenue concernée ; par défaut la première taxe
            ayant un restant à prélever.

        Achat : D fournisseur / C retenue à reverser. Vente : D retenue
        subie / C client. L'OD est rapprochée avec la facture puis la
        ligne de retenue est enregistrée."""
        self.ensure_one()

        if not self.is_invoice(include_receipts=False):
            raise UserError(_(
                "Cette action n'est disponible que sur les factures et "
                "avoirs."))
        if self.state != 'posted':
            raise UserError(_(
                "La facture doit être validée avant de comptabiliser "
                "la retenue."))
        tax = tax or self._aib_first_pending_tax()
        if not tax:
            raise UserError(_(
                "Aucune retenue restant à prélever sur cette facture."))
        if tax not in self.withholding_tax_ids:
            raise UserError(_(
                "La taxe %s n'est pas une taxe retenue de cette facture.")
                % tax.display_name)
        currency = self.currency_id
        remaining, remaining_base = self._aib_tax_remaining(tax)
        if currency.is_zero(remaining):
            raise UserError(_(
                "La retenue %s de cette facture a déjà été entièrement "
                "prélevée.") % tax.name)
        aib_amount = currency.round(amount) if amount else remaining
        if currency.compare_amounts(aib_amount, 0.0) <= 0:
            raise UserError(_("Le montant à retenir doit être positif."))
        if currency.compare_amounts(aib_amount, remaining) > 0:
            raise UserError(_(
                "Le montant à retenir (%(a)s) dépasse le restant à "
                "prélever pour %(t)s (%(r)s).",
                a=aib_amount, t=tax.name, r=remaining))
        if currency.compare_amounts(aib_amount, remaining) == 0:
            base_amount = remaining_base
        else:
            base_amount = currency.round(
                remaining_base * aib_amount / remaining)

        aib_account = self._aib_withholding_account(tax)
        if not aib_account:
            raise UserError(_(
                "Aucun compte de retenue (« à reverser » pour les achats, "
                "« subie » pour les ventes) n'est configuré sur la taxe "
                "%s. Renseignez-le sur la fiche taxe, onglet Fichier "
                "EDI.") % tax.display_name)
        journal = tax.aib_payment_journal_id
        if not journal:
            raise UserError(_(
                "Aucun journal d'OD n'est configuré sur la taxe %s "
                "pour la comptabilisation manuelle de la retenue. "
                "Renseignez le champ « Journal pour la retenue "
                "(OD) » sur la fiche taxe, onglet Fichier EDI.")
                % tax.display_name)

        payable_lines = self.line_ids.filtered(
            lambda l: l.account_id.account_type
                      in ('liability_payable', 'asset_receivable')
                      and not l.reconciled)
        if not payable_lines:
            raise UserError(_(
                "Impossible de trouver une ligne de tiers ouverte "
                "sur cette facture. Si elle est déjà entièrement "
                "lettrée, il n'y a plus rien à imputer."))
        invoice_payable = payable_lines[0]
        payable_account = invoice_payable.account_id

        residual = abs(invoice_payable.amount_residual_currency
                       or invoice_payable.amount_residual)
        if currency.compare_amounts(residual, aib_amount) < 0:
            raise UserError(_(
                "Le résiduel ouvert sur la facture (%(residual)s) est "
                "inférieur au montant à retenir (%(aib)s). "
                "Vérifiez le paiement déjà enregistré : il devrait "
                "correspondre au net (part réglée − retenues).",
                residual=residual, aib=aib_amount))

        od_date = aib_date or fields.Date.context_today(self)
        credit_partner = self.move_type in ('in_invoice', 'out_refund')
        if credit_partner:
            payable_debit, payable_credit = aib_amount, 0.0
            aib_debit, aib_credit = 0.0, aib_amount
        else:
            payable_debit, payable_credit = 0.0, aib_amount
            aib_debit, aib_credit = aib_amount, 0.0

        od = self.env['account.move'].create({
            'journal_id': journal.id,
            'date': od_date,
            'ref': _("Retenue %(t)s sur %(n)s", t=tax.name,
                     n=self.name or _('facture')),
            'move_type': 'entry',
            'partner_id': self.partner_id.id,
            'line_ids': [
                (0, 0, {
                    'name': _("Retenue %(t)s - %(n)s", t=tax.name,
                              n=self.name or ''),
                    'account_id': payable_account.id,
                    'partner_id': self.partner_id.id,
                    'debit': payable_debit,
                    'credit': payable_credit,
                }),
                (0, 0, {
                    'name': _("%(t)s %(k)s - %(n)s", t=tax.name,
                              k=_("subie") if self._aib_is_sale()
                              else _("à reverser"),
                              n=self.name or ''),
                    'account_id': aib_account.id,
                    'partner_id': self.partner_id.id,
                    'debit': aib_debit,
                    'credit': aib_credit,
                }),
            ],
        })
        od.action_post()

        od_payable_line = od.line_ids.filtered(
            lambda l: l.account_id.id == payable_account.id)
        to_reconcile = (invoice_payable + od_payable_line).filtered(
            lambda l: not l.reconciled)
        if len(to_reconcile) >= 2:
            to_reconcile.reconcile()

        self._aib_register_withholding(
            amount=aib_amount, base=base_amount, date=od_date,
            entry_move=od, origin='manual', paid_amount=aib_amount,
            tax=tax)

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Retenue comptabilisée"),
                'message': _(
                    "Une OD datée du %(d)s a été créée dans le "
                    "journal %(j)s et rapprochée avec la facture. "
                    "Retenue %(t)s : %(a)s. Restant à prélever (toutes "
                    "taxes) : %(r)s.",
                    d=od_date, j=journal.name, t=tax.name, a=aib_amount,
                    r=self.aib_remaining_amount),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def action_open_aib_payment_entry(self):
        """Ouvre l'écriture de la dernière retenue."""
        self.ensure_one()
        if not self.aib_payment_entry_id:
            raise UserError(_(
                "Aucune écriture de retenue n'a été créée pour "
                "cette facture."))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.aib_payment_entry_id.id,
            'view_mode': 'form',
            'target': 'current',
        }
