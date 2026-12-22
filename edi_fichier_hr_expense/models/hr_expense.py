# -*- coding: utf-8 -*-
from odoo import api, fields, models


class HrExpense(models.Model):
    _inherit = 'hr.expense'

    apply_aib_withholding = fields.Boolean(
        string="Appliquer la retenue AIB",
        default=False,
        copy=False,
        help="Active/désactive la retenue AIB pour cette dépense. "
             "Quand l'interrupteur est sur ON, la taxe AIB est demandée "
             "et le montant à retenir est affiché. Il sera intégré au "
             "remboursement. Quand il est sur OFF, aucune retenue AIB "
             "n'est calculée ni appliquée.")

    aib_payment_tax_id = fields.Many2one(
        'account.tax',
        string="Taxe AIB au paiement",
        domain="[('edi_tax_category', '=', 'aib_payment'),"
               " ('company_id', '=', company_id)]",
        help="Taxe AIB à retenir au moment du remboursement de la note "
             "de frais (typiquement l'AIB 3 % sur prestations de "
             "service). À sélectionner manuellement lorsque "
             "l'interrupteur « Appliquer la retenue AIB » est activé.")

    aib_payment_amount = fields.Monetary(
        string="Montant AIB à retenir",
        compute='_compute_aib_payment_amount',
        currency_field='currency_id',
        store=False,
        help="Calculé : Montant HT de la dépense × taux de la taxe AIB. "
             "Affiché uniquement lorsque l'interrupteur « Appliquer la "
             "retenue AIB » est activé.")

    aib_payment_processed = fields.Boolean(
        string="Retenue AIB comptabilisée",
        copy=False, readonly=True, default=False)

    aib_payment_date = fields.Date(
        string="Date de retenue AIB",
        copy=False, readonly=True,
        help="Date à laquelle la retenue AIB a été constatée. C'est "
             "cette date qui sert à rattacher la retenue à la "
             "déclaration EDI mensuelle.")

    aib_payment_entry_id = fields.Many2one(
        'account.move',
        string="Écriture du paiement avec retenue",
        copy=False, readonly=True, ondelete='set null',
        help="Mouvement comptable du paiement qui a intégré la "
             "retenue AIB (write-off au paiement).")

    # ------------------------------------------------------------------
    # Calcul du montant de la retenue
    # ------------------------------------------------------------------
    @api.depends('untaxed_amount_currency', 'aib_payment_tax_id',
                 'aib_payment_tax_id.amount', 'currency_id',
                 'apply_aib_withholding')
    def _compute_aib_payment_amount(self):
        for exp in self:
            tax = exp.aib_payment_tax_id
            base = exp.untaxed_amount_currency or 0.0
            if (exp.apply_aib_withholding and tax and exp.currency_id
                    and base):
                exp.aib_payment_amount = exp.currency_id.round(
                    base * tax.amount / 100.0)
            else:
                exp.aib_payment_amount = 0.0

    # ------------------------------------------------------------------
    # Gestion de l'interrupteur AIB
    # ------------------------------------------------------------------
    @api.onchange('apply_aib_withholding')
    def _onchange_apply_aib_withholding(self):
        """Quand on désactive l'interrupteur, on remet la taxe AIB à
        vide pour éviter de laisser une valeur orpheline et masquée
        dans la base."""
        for exp in self:
            if exp.aib_payment_processed:
                continue
            if not exp.apply_aib_withholding:
                exp.aib_payment_tax_id = False
