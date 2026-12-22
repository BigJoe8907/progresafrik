# -*- coding: utf-8 -*-
"""
Fix Balance — Bénéfices/Pertes Non Distribués (equity_unaffected)

PROBLÈME :
    Odoo affiche dans la balance une ligne virtuelle
    "Bénéfices/pertes non distribués" (compte sans code).
    Ce montant représente les P&L des exercices antérieurs non clôturés.
    Il déséquilibre la balance SYSCOHADA car il n'est rattaché à aucun
    compte comptable formel (1301, 121, etc.).

SOURCE ODOO (account_general_ledger.py) :
    equity_unaffected = SUM(balance)
      WHERE account.include_initial_balance = FALSE   ← comptes P&L 6x/7x
        AND date <= fiscal_year_start - 1              ← avant l'exercice
        AND state != 'cancel'

SOLUTION :
    Ce wizard calcule ce montant exactement comme Odoo et génère
    une écriture OD qui le transfère vers le compte SYSCOHADA choisi
    (ex : 1301 — Résultat en instance d'affectation).

    Après validation de cette écriture :
    ✅ La ligne virtuelle disparaît de la balance (= 0)
    ✅ Le compte cible (1301) absorbe le montant
    ✅ La balance est équilibrée
    ✅ Le bilan ECF est équilibré
"""

from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError
from datetime import timedelta
import logging

_logger = logging.getLogger(__name__)


class EquityBalanceWizard(models.TransientModel):
    _name = 'ecf.equity.balance.wizard'
    _description = 'Correction Balance — Bénéfices/Pertes Non Distribués'

    # ── Champs ────────────────────────────────────────────────────────────

    company_id = fields.Many2one(
        'res.company', string='Société',
        required=True, default=lambda s: s.env.company,
    )
    date_debut_exercice = fields.Date(
        string='Début de l\'exercice en cours',
        required=True,
        default=lambda s: fields.Date.today().replace(month=1, day=1),
        help='Date du premier jour de l\'exercice comptable courant.\n'
             'L\'equity_unaffected = solde des comptes P&L avant cette date.',
    )
    journal_id = fields.Many2one(
        'account.journal', string='Journal OD',
        required=True,
        domain="[('type', '=', 'general'), ('company_id', '=', company_id)]",
    )
    compte_cible_id = fields.Many2one(
        'account.account', string='Compte SYSCOHADA cible',
        required=True,
        domain="[('company_ids', 'in', company_id)]",
        help='Compte qui recevra le solde.\n'
             '• Solde CRÉDITEUR (bénéfice) → 1301 Résultat en instance (Bénéfice)\n'
             '• Solde DÉBITEUR (perte)     → 1309 Résultat en instance (Perte)',
    )

    # ── Champs calculés (lecture seule) ───────────────────────────────────

    solde_calcule = fields.Float(
        string='Solde "Bénéfices/pertes non distribués"',
        readonly=True, compute='_compute_solde',
        help='Montant calculé exactement comme Odoo (include_initial_balance=False).',
    )
    solde_signe = fields.Char(
        string='Nature', readonly=True, compute='_compute_solde',
    )
    compte_source_info = fields.Char(
        string='Compte source (virtuel Odoo)',
        readonly=True, compute='_compute_solde',
    )
    ecriture_info = fields.Text(
        string='Écriture qui sera générée',
        readonly=True, compute='_compute_ecriture_info',
    )

    # ── Calcul du solde ───────────────────────────────────────────────────

    @api.depends('company_id', 'date_debut_exercice')
    def _compute_solde(self):
        for rec in self:
            bal = rec._get_equity_unaffected_balance()
            rec.solde_calcule = abs(bal)
            if bal < -0.01:
                rec.solde_signe = 'CRÉDITEUR — Bénéfice (à affecter en 1301)'
            elif bal > 0.01:
                rec.solde_signe = 'DÉBITEUR — Perte (à affecter en 1309)'
            else:
                rec.solde_signe = 'Solde nul — aucune écriture nécessaire'

            # Compter les comptes P&L concernés (ORM : n'avorte pas la transaction)
            try:
                nb = self.env['account.account'].sudo().search_count([
                    ('include_initial_balance', '=', False),
                    ('company_ids', 'in', rec.company_id.id),
                ])
            except Exception:
                nb = 0
            rec.compte_source_info = (
                f'Comptes P&L (include_initial_balance=False) · {nb} comptes concernés'
            )

    @api.depends('solde_calcule', 'solde_signe', 'compte_cible_id', 'date_debut_exercice', 'company_id')
    def _compute_ecriture_info(self):
        for rec in self:
            if not rec.compte_cible_id or abs(rec.solde_calcule) < 0.01:
                rec.ecriture_info = 'Définissez le compte cible et la date pour voir l\'écriture.'
                continue

            bal = rec._get_equity_unaffected_balance()
            date_od = rec.date_debut_exercice - timedelta(days=1)
            cible = f'[{rec.compte_cible_id.code}] {rec.compte_cible_id.name}'

            # Trouver le compte source equity_unaffected pour l'affichage
            src_acc = rec.env['account.account'].sudo().search([
                ('account_type', '=', 'equity_unaffected'),
                ('company_ids', 'in', rec.company_id.id),
            ], limit=1)
            if not src_acc:
                src_acc = rec.env['account.account'].sudo().search([
                    ('account_type', '=', 'equity_unaffected'),
                ], limit=1)
            source = f'[{src_acc.code}] {src_acc.name}' if src_acc else 'Compte Bénéfices non distribués'

            if bal < 0:
                rec.ecriture_info = (
                    f'Date    : {date_od.strftime("%d/%m/%Y")}\n'
                    f'Journal : Opérations Diverses\n\n'
                    f'DÉBIT  → {source:<40} {abs(bal):>15,.0f} FCFA\n'
                    f'CRÉDIT → {cible:<40} {abs(bal):>15,.0f} FCFA\n\n'
                    f'Effet : "{source}" est soldé\n'
                    f'        "{cible}" reçoit {abs(bal):,.0f} FCFA'
                )
            else:
                rec.ecriture_info = (
                    f'Date    : {date_od.strftime("%d/%m/%Y")}\n'
                    f'Journal : Opérations Diverses\n\n'
                    f'DÉBIT  → {cible:<40} {abs(bal):>15,.0f} FCFA\n'
                    f'CRÉDIT → {source:<40} {abs(bal):>15,.0f} FCFA\n\n'
                    f'Effet : "{source}" est soldé\n'
                    f'        "{cible}" absorbe la perte de {abs(bal):,.0f} FCFA'
                )

    # ── Méthode de calcul (logique exacte d'Odoo) ────────────────────────

    def _get_equity_unaffected_balance(self):
        """
        Calcule l'equity_unaffected EXACTEMENT comme Odoo :
          account_general_ledger._get_options_unaffected_earnings()

        Domaine Odoo :
          account.include_initial_balance = False   ← comptes P&L
          date <= fiscal_year_date_from - 1          ← avant l'exercice
          state != 'cancel'                          ← inclut draft + posted

        Retourne : float (négatif = créditeur = bénéfice antérieur)
        """
        self.ensure_one()
        if not self.date_debut_exercice or not self.company_id:
            return 0.0

        date_limite = self.date_debut_exercice - timedelta(days=1)

        # ── SQL avec savepoint (évite l'avortement de transaction) ────────
        # CRUCIAL : env.cr.execute() qui échoue avorte toute la transaction
        # PostgreSQL. Le context manager cr.savepoint() rollback ce bloc
        # automatiquement en cas d'erreur, sans avorter le reste.
        try:
            with self.env.cr.savepoint():
                self.env.cr.execute("""
                    SELECT COALESCE(SUM(aml.balance), 0.0)
                    FROM   account_move_line   aml
                    JOIN   account_account     aa  ON aa.id  = aml.account_id
                    JOIN   account_move        am  ON am.id  = aml.move_id
                    WHERE  aa.include_initial_balance = FALSE
                      AND  aml.date        <= %s
                      AND  aml.company_id   = %s
                      AND  am.state        != 'cancel'
                """, (date_limite, self.company_id.id))
                row = self.env.cr.fetchone()
            sql_bal = float(row[0]) if row else 0.0
            if abs(sql_bal) > 0.01:
                return sql_bal
        except Exception as e:
            _logger.warning('ECF equity_balance SQL error: %s', e)

        # ── Fallback ORM ──────────────────────────────────────────────────
        try:
            accounts = self.env['account.account'].sudo().search([
                ('include_initial_balance', '=', False),
                ('company_ids', 'in', self.company_id.id),
            ])
            if not accounts:
                return 0.0
            res = self.env['account.move.line'].sudo()._read_group(
                domain=[
                    ('account_id', 'in', accounts.ids),
                    ('date', '<=', date_limite),
                    ('company_id', '=', self.company_id.id),
                    ('parent_state', '!=', 'cancel'),
                ],
                groupby=[], aggregates=['balance:sum'],
            )
            return (res[0][0] or 0.0) if res else 0.0
        except Exception as e:
            _logger.warning('ECF equity_balance ORM error: %s', e)
            return 0.0

    # ── Action : générer l'écriture ───────────────────────────────────────

    def action_generer_ecriture(self):
        """Génère et ouvre l'écriture OD de régularisation."""
        self.ensure_one()

        bal = self._get_equity_unaffected_balance()

        if abs(bal) < 0.01:
            raise UserError(_(
                'Le solde "Bénéfices/pertes non distribués" est nul.\n'
                'Aucune écriture nécessaire.'
            ))

        if not self.compte_cible_id:
            raise ValidationError(_('Veuillez sélectionner le compte SYSCOHADA cible.'))
        if not self.journal_id:
            raise ValidationError(_('Veuillez sélectionner le journal OD.'))

        date_od = self.date_debut_exercice - timedelta(days=1)
        montant = abs(bal)

        # ── Trouver le compte source : equity_unaffected (999999) ─────────
        # On cherche en priorité le compte de type equity_unaffected
        # car c'est lui qui porte virtuellement le solde dans Odoo.
        # On NE prend PAS un compte P&L (6x/7x) — ça distordrait le CDR.
        compte_source = None

        # 1. Chercher par account_type = equity_unaffected
        compte_source = self.env['account.account'].sudo().search([
            ('account_type', '=', 'equity_unaffected'),
            ('company_ids', 'in', self.company_id.id),
        ], limit=1)

        # 2. Fallback : chercher sans filtre company
        if not compte_source:
            compte_source = self.env['account.account'].sudo().search([
                ('account_type', '=', 'equity_unaffected'),
            ], limit=1)

        # 3. Fallback : chercher par code 999999
        if not compte_source:
            compte_source = self.env['account.account'].sudo().search([
                ('code', 'like', '9999'),
                ('company_ids', 'in', self.company_id.id),
            ], limit=1)

        # 4. Dernier recours : chercher par nom
        if not compte_source:
            compte_source = self.env['account.account'].sudo().search([
                ('name', 'ilike', 'non distribu'),
                ('company_ids', 'in', self.company_id.id),
            ], limit=1)

        if not compte_source:
            raise UserError(_(
                'Compte "Bénéfices/pertes non distribués" (equity_unaffected) introuvable.\n\n'
                'Allez dans Comptabilité → Configuration → Plan comptable\n'
                'et créez un compte de type "Bénéfices/pertes non distribués"\n'
                'ou cherchez le compte 999999.'
            ))

        # Construction des lignes selon le sens du solde
        if bal < 0:
            # Créditeur (bénéfice) : DÉBIT equity_unaffected, CRÉDIT cible (1301)
            lines = [
                (0, 0, {
                    'account_id': compte_source.id,
                    'name': _('Régularisation — Bénéfices antérieurs non affectés'),
                    'debit': montant,
                    'credit': 0.0,
                }),
                (0, 0, {
                    'account_id': self.compte_cible_id.id,
                    'name': _('Régularisation — Bénéfices antérieurs non affectés'),
                    'debit': 0.0,
                    'credit': montant,
                }),
            ]
        else:
            # Débiteur (perte) : DÉBIT cible (1309), CRÉDIT equity_unaffected
            lines = [
                (0, 0, {
                    'account_id': self.compte_cible_id.id,
                    'name': _('Régularisation — Pertes antérieures non affectées'),
                    'debit': montant,
                    'credit': 0.0,
                }),
                (0, 0, {
                    'account_id': compte_source.id,
                    'name': _('Régularisation — Pertes antérieures non affectées'),
                    'debit': 0.0,
                    'credit': montant,
                }),
            ]

        move = self.env['account.move'].create({
            'move_type':  'entry',
            'journal_id': self.journal_id.id,
            'date':       date_od,
            'ref':        _('Régularisation Bénéfices/Pertes Non Distribués — ECF SYSCOHADA'),
            'company_id': self.company_id.id,
            'line_ids':   lines,
        })

        return {
            'type':      'ir.actions.act_window',
            'name':      _('Écriture de régularisation'),
            'res_model': 'account.move',
            'res_id':    move.id,
            'view_mode': 'form',
            'target':    'current',
        }

    def action_recalculer(self):
        """Recalcule le solde (bouton rafraîchir)."""
        return {
            'type':    'ir.actions.act_window',
            'res_model': self._name,
            'res_id':  self.id,
            'view_mode': 'form',
            'target':  'new',
        }
