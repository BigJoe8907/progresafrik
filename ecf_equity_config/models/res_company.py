# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class ResCompany(models.Model):
    _inherit = 'res.company'

    # ── Compte SYSCOHADA cible pour les bénéfices non distribués ─────────────

    ecf_unaffected_account_id = fields.Many2one(
        comodel_name='account.account',
        string='Compte bénéfices non distribués (ECF)',
        domain="[('company_ids', 'in', id), "
               "('account_type', 'not in', ['asset_receivable','asset_payable'])]",
        help=(
            "Compte SYSCOHADA qui recevra le solde du compte système Odoo "
            "\"Bénéfices/pertes non distribués\" (equity_unaffected).\n\n"
            "En SYSCOHADA, ce montant va typiquement sur :\n"
            "  • 1301 — Résultat en instance d'affectation (Bénéfice)\n"
            "  • 1211 — Report à nouveau créditeur\n\n"
            "Une fois ce compte défini, utilisez le bouton "
            "\"Générer l'écriture de régularisation\" pour créer l'OD."
        ),
    )

    ecf_unaffected_journal_id = fields.Many2one(
        comodel_name='account.journal',
        string='Journal de régularisation',
        domain="[('type', '=', 'general'), ('company_id', '=', id)]",
        help="Journal OD utilisé pour l'écriture de régularisation.",
    )

    # ── Méthode utilitaire pour le module ECF ────────────────────────────────

    def ecf_get_unaffected_balance(self, date_to):
        """
        Retourne le solde du compte equity_unaffected d'Odoo jusqu'à date_to.
        Utilisé par le module ECF pour alimenter M17 (Report à nouveau).
        """
        self.ensure_one()

        # 1. Chercher le compte système equity_unaffected
        ua_account = self.env['account.account'].sudo().search([
            ('account_type', '=', 'equity_unaffected'),
            ('company_ids', 'in', self.id),
        ], limit=1)

        if not ua_account:
            # Chercher sans restriction company (certaines configs Odoo)
            ua_account = self.env['account.account'].sudo().search([
                ('account_type', '=', 'equity_unaffected'),
            ], limit=1)

        if not ua_account:
            return 0.0

        # 2. Calculer le solde
        result = self.env['account.move.line'].sudo()._read_group(
            domain=[
                ('account_id', '=', ua_account.id),
                ('date', '<=', date_to),
                ('parent_state', '=', 'posted'),
                ('company_id', '=', self.id),
            ],
            groupby=[],
            aggregates=['balance:sum'],
        )
        return (result[0][0] or 0.0) if result else 0.0
