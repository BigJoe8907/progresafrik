# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

ACOMPTE_ACCOUNT_CODE = '419100'
ACOMPTE_METHOD_NAME = "Acompte"
ACOMPTE_JOURNAL_CODE = 'ACPT'


class ResCompany(models.Model):
    _inherit = 'res.company'

    pos_acompte_account_id = fields.Many2one(
        'account.account', string="Compte d'acomptes clients",
        domain="[('account_type', '=', 'liability_current')]",
        help="Compte crédité à l'encaissement d'un acompte et débité au "
             "retrait de la commande : 419100 « Clients, avances et acomptes "
             "reçus ».")
    pos_acompte_journal_id = fields.Many2one(
        'account.journal', string="Journal de repli des acomptes",
        domain="[('type', '=', 'general')]",
        help="Les écritures d'acomptes sont passées dans le journal de la "
             "CAISSE concernée (ou du mode de paiement utilisé). Ce journal "
             "n'est qu'un repli, si la session n'a pas de journal de caisse.")

    @api.model
    def _acompte_journal_hardening(self):
        """Réglages du journal technique d'imputation des acomptes.

        Ce journal doit être de type banque (contrainte des modes de paiement
        POS) mais aucun argent réel n'y transite : il ne sert qu'à imputer
        l'avance du client. Sans ces deux réglages, il apparaît dans le tableau
        de bord comptable comme un vrai compte bancaire et l'ouverture de sa
        carte casse l'écran de rapprochement d'Odoo (« Invalid ids list » :
        source de relevés indéfinie et aucun relevé à lire)."""
        return {
            'show_on_dashboard': False,
            'bank_statements_source': 'file_import',
        }

    def action_setup_pos_acompte(self):
        """Prépare la configuration : compte d'avances clients, journal d'OD et
        mode de paiement « Acompte » (ajouté aux points de vente)."""
        Account = self.env['account.account']
        Method = self.env['pos.payment.method']
        for company in self:
            account = company.pos_acompte_account_id
            if not account:
                account = Account.with_company(company).search(
                    [('code', '=like', ACOMPTE_ACCOUNT_CODE + '%'),
                     ('company_ids', 'in', company.id)], limit=1)
            if not account:
                raise UserError(_(
                    "Compte %(c)s introuvable pour %(s)s : créez-le "
                    "(« Clients, avances et acomptes reçus ») puis relancez.",
                    c=ACOMPTE_ACCOUNT_CODE, s=company.name))
            if not account.reconcile:
                account.reconcile = True
            # Les comptes transitoires des journaux de caisse doivent être
            # lettrables : sinon les mouvements de caisse (acomptes, sorties de
            # recette) restent bloqués « à rapprocher » et leur contrepartie
            # n'atteint jamais son compte définitif.
            suspense = self.env['account.journal'].search([
                ('type', 'in', ('cash', 'bank')),
                ('company_id', '=', company.id),
            ]).mapped('suspense_account_id').filtered(lambda a: not a.reconcile)
            if suspense:
                suspense.write({'reconcile': True})
            journal = company.pos_acompte_journal_id or \
                self.env['account.journal'].search(
                    [('type', '=', 'general'),
                     ('company_id', '=', company.id)], limit=1)
            if not journal:
                raise UserError(_(
                    "Aucun journal d'opérations diverses pour %s.", company.name))
            company.write({
                'pos_acompte_account_id': account.id,
                'pos_acompte_journal_id': journal.id,
            })
            # Mode de paiement d'imputation : journal bancaire dédié, dont le
            # compte d'encaissements en attente est le compte d'avances : la
            # clôture de session débite alors l'avance du client.
            method = Method.search([('is_acompte', '=', True),
                                    ('company_id', '=', company.id)], limit=1)
            if not method:
                pay_journal = self.env['account.journal'].search(
                    [('code', '=', ACOMPTE_JOURNAL_CODE),
                     ('company_id', '=', company.id)], limit=1)
                if not pay_journal:
                    pay_journal = self.env['account.journal'].create(dict({
                        'name': "Acomptes clients (POS)",
                        'code': ACOMPTE_JOURNAL_CODE,
                        'type': 'bank',
                        'company_id': company.id,
                        'default_account_id': account.id,
                    }, **self._acompte_journal_hardening()))
                else:
                    pay_journal.write(self._acompte_journal_hardening())
                method = Method.create({
                    'name': ACOMPTE_METHOD_NAME,
                    'is_acompte': True,
                    'journal_id': pay_journal.id,
                    'outstanding_account_id': account.id,
                    'split_transactions': True,
                    'company_id': company.id,
                })
            else:
                method.write({'outstanding_account_id': account.id,
                              'split_transactions': True})
                if method.journal_id:
                    method.journal_id.write(self._acompte_journal_hardening())
            configs = self.env['pos.config'].search(
                [('company_id', '=', company.id)])
            for config in configs:
                if method not in config.payment_method_ids:
                    config.payment_method_ids = [(4, method.id)]
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': _("Acomptes configurés : compte d'avances, journal "
                             "et mode de paiement « Acompte » ajoutés aux "
                             "points de vente."),
            },
        }
