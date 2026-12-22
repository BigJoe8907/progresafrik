# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class EquityTransferWizard(models.TransientModel):
    """
    Wizard pour générer l'écriture comptable OD qui transfère
    le solde du compte système Odoo "Bénéfices/pertes non distribués"
    vers le compte SYSCOHADA configuré (ex: 1301).
    """
    _name = 'ecf.equity.transfer.wizard'
    _description = 'Régularisation Bénéfices/Pertes Non Distribués'

    company_id = fields.Many2one(
        'res.company',
        string='Société',
        required=True,
        default=lambda self: self.env.company,
    )
    date = fields.Date(
        string='Date de l\'écriture',
        required=True,
        default=fields.Date.today,
        help="Généralement le 01/01 de l'exercice en cours, ou la date de régularisation.",
    )
    target_account_id = fields.Many2one(
        'account.account',
        string='Compte SYSCOHADA cible',
        required=True,
        help="Compte qui recevra le solde (ex: 1301, 1211…)",
    )
    journal_id = fields.Many2one(
        'account.journal',
        string='Journal',
        required=True,
        domain="[('type', '=', 'general'), ('company_id', '=', company_id)]",
        help="Journal des Opérations Diverses (OD)",
    )
    source_account_id = fields.Many2one(
        'account.account',
        string='Compte source (Odoo système)',
        readonly=True,
        help="Compte Odoo equity_unaffected détecté automatiquement.",
    )
    solde = fields.Monetary(
        string='Solde à transférer',
        readonly=True,
        currency_field='currency_id',
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
    )
    info = fields.Text(
        string='Information',
        readonly=True,
    )

    @api.onchange('company_id')
    def _onchange_company(self):
        """Détecter automatiquement le compte equity_unaffected et son solde."""
        if not self.company_id:
            return

        # Charger les valeurs depuis la config de la société
        company = self.company_id
        if company.ecf_unaffected_account_id:
            self.target_account_id = company.ecf_unaffected_account_id
        if company.ecf_unaffected_journal_id:
            self.journal_id = company.ecf_unaffected_journal_id

        # Trouver le compte système equity_unaffected
        ua = self.env['account.account'].sudo().search([
            ('account_type', '=', 'equity_unaffected'),
            ('company_ids', 'in', self.company_id.id),
        ], limit=1)
        if not ua:
            ua = self.env['account.account'].sudo().search([
                ('account_type', '=', 'equity_unaffected'),
            ], limit=1)

        if ua:
            self.source_account_id = ua
            # Calculer le solde actuel
            result = self.env['account.move.line'].sudo()._read_group(
                domain=[
                    ('account_id', '=', ua.id),
                    ('parent_state', '=', 'posted'),
                    ('company_id', '=', self.company_id.id),
                ],
                groupby=[],
                aggregates=['balance:sum'],
            )
            bal = (result[0][0] or 0.0) if result else 0.0
            self.solde = abs(bal)
            is_credit = bal < 0
            self.info = (
                f"Compte source détecté : [{ua.code or 'sans code'}] {ua.name}\n"
                f"Solde actuel          : {bal:,.0f} FCFA "
                f"({'créditeur = bénéfice' if is_credit else 'débiteur = perte'})\n\n"
                f"L'écriture créera :\n"
                f"  DÉBIT  → [{ua.code or 'sans code'}] {ua.name} : {abs(bal):,.0f}\n"
                f"  CRÉDIT → [{self.target_account_id.code}] "
                f"{self.target_account_id.name} : {abs(bal):,.0f}"
                if self.target_account_id and is_credit else
                f"Compte source détecté : [{ua.code or 'sans code'}] {ua.name}\n"
                f"Solde actuel          : {bal:,.0f} FCFA "
                f"({'créditeur = bénéfice' if is_credit else 'débiteur = perte'})"
            )
        else:
            self.source_account_id = False
            self.solde = 0.0
            self.info = (
                "⚠️ Aucun compte 'equity_unaffected' trouvé dans Odoo.\n"
                "Le compte système n'existe pas ou n'a aucun mouvement."
            )

    @api.onchange('target_account_id')
    def _onchange_target(self):
        self._onchange_company()

    def action_generate_entry(self):
        """Génère l'écriture OD de régularisation."""
        self.ensure_one()

        if not self.source_account_id:
            raise UserError(_(
                "Aucun compte 'Bénéfices/pertes non distribués' (equity_unaffected) "
                "trouvé dans Odoo. Vérifiez la configuration de votre plan comptable."
            ))
        if not self.target_account_id:
            raise UserError(_("Veuillez sélectionner le compte SYSCOHADA cible."))
        if not self.journal_id:
            raise UserError(_("Veuillez sélectionner un journal OD."))

        # Calculer le solde courant
        result = self.env['account.move.line'].sudo()._read_group(
            domain=[
                ('account_id', '=', self.source_account_id.id),
                ('parent_state', '=', 'posted'),
                ('company_id', '=', self.company_id.id),
            ],
            groupby=[],
            aggregates=['balance:sum'],
        )
        bal = (result[0][0] or 0.0) if result else 0.0

        if abs(bal) < 0.01:
            raise UserError(_(
                "Le compte 'Bénéfices/pertes non distribués' a un solde nul. "
                "Aucune écriture nécessaire."
            ))

        # Construire les lignes
        # bal < 0 → créditeur (bénéfice) → débit source, crédit cible
        # bal > 0 → débiteur (perte)     → crédit source, débit cible
        is_credit = bal < 0
        amount = abs(bal)

        if is_credit:
            # Bénéfice : débit compte Odoo / crédit compte SYSCOHADA
            lines = [
                (0, 0, {
                    'account_id': self.source_account_id.id,
                    'name': _('Régularisation bénéfices non distribués'),
                    'debit': amount,
                    'credit': 0.0,
                }),
                (0, 0, {
                    'account_id': self.target_account_id.id,
                    'name': _('Régularisation bénéfices non distribués'),
                    'debit': 0.0,
                    'credit': amount,
                }),
            ]
        else:
            # Perte : crédit compte Odoo / débit compte SYSCOHADA
            lines = [
                (0, 0, {
                    'account_id': self.source_account_id.id,
                    'name': _('Régularisation pertes non distribuées'),
                    'debit': 0.0,
                    'credit': amount,
                }),
                (0, 0, {
                    'account_id': self.target_account_id.id,
                    'name': _('Régularisation pertes non distribuées'),
                    'debit': amount,
                    'credit': 0.0,
                }),
            ]

        # Créer la pièce
        move = self.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': self.journal_id.id,
            'date': self.date,
            'ref': _('Régularisation bénéfices/pertes non distribués — ECF SYSCOHADA'),
            'company_id': self.company_id.id,
            'line_ids': lines,
        })

        # Sauvegarder la config dans la société
        self.company_id.write({
            'ecf_unaffected_account_id': self.target_account_id.id,
            'ecf_unaffected_journal_id': self.journal_id.id,
        })

        # Ouvrir la pièce créée
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': move.id,
            'view_mode': 'form',
            'target': 'current',
        }
