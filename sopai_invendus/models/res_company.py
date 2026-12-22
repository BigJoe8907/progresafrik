# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError

# Schéma de comptes proposé par la comptable (mail Iris, provisoire dans
# l'attente de la validation du CAC) : (code, libellé, type, champ société)
INVENDUS_ACCOUNTS = [
    ('361000', "Produits finis – boutique",
     'asset_current', 'invendus_account_stock_id'),
    ('361100', "Produits finis – invendus à remettre en vente",
     'asset_current', 'invendus_account_resell_id'),
    ('361200', "Produits finis – invendus à transformer",
     'asset_current', 'invendus_account_transform_id'),
    ('361300', "Produits transformés issus d'invendus",
     'asset_current', 'invendus_account_transformed_id'),
    ('736000', "Variation des stocks de produits finis",
     'income', 'invendus_account_variation_id'),
    ('736190', "Variation des stocks – écarts d'inventaire produits finis",
     'income', 'invendus_account_ecart_id'),
    ('658100', "Dons en nature – produits finis",
     'expense', 'invendus_account_donation_id'),
    ('658200', "Pertes sur invendus détruits",
     'expense', 'invendus_account_destroy_id'),
    ('658210', "Pertes sur produits périmés / non conformes",
     'expense', 'invendus_account_perime_id'),
    ('658220', "Pertes sur casse / avaries boutique",
     'expense', 'invendus_account_casse_id'),
]


class ResCompany(models.Model):
    _inherit = 'res.company'

    invendus_journal_id = fields.Many2one(
        'account.journal', string="Journal des invendus (OD)",
        domain="[('type', '=', 'general')]")
    invendus_validator_ids = fields.Many2many(
        'res.users', 'res_company_invendus_validator_rel',
        'company_id', 'user_id', string="Validateurs des invendus (direction)",
        help="Direction : seuls utilisateurs habilités à valider un "
             "« Traiter les invendus ». "
             "Vide = n'importe quel utilisateur peut valider.")
    invendus_account_stock_id = fields.Many2one(
        'account.account', string="361000 Produits finis – boutique")
    invendus_account_resell_id = fields.Many2one(
        'account.account', string="361100 Invendus à remettre en vente")
    invendus_account_transform_id = fields.Many2one(
        'account.account', string="361200 Invendus à transformer")
    invendus_account_transformed_id = fields.Many2one(
        'account.account', string="361300 Produits transformés issus d'invendus")
    invendus_account_variation_id = fields.Many2one(
        'account.account', string="736000 Variation des stocks")
    invendus_account_ecart_id = fields.Many2one(
        'account.account', string="736190 Écarts d'inventaire")
    invendus_account_donation_id = fields.Many2one(
        'account.account', string="658100 Dons en nature")
    invendus_account_destroy_id = fields.Many2one(
        'account.account', string="658200 Pertes invendus détruits")
    invendus_account_perime_id = fields.Many2one(
        'account.account', string="658210 Pertes produits périmés")
    invendus_account_casse_id = fields.Many2one(
        'account.account', string="658220 Pertes casse / avaries")

    def action_setup_invendus_accounts(self):
        """Crée (ou renomme) les comptes du schéma invendus et remplit la
        configuration de la société. Réutilise un compte existant portant le
        même code ; ne touche jamais un compte qui a déjà des écritures sans
        prévenir (le renommage seul est sans risque)."""
        Account = self.env['account.account']
        for company in self:
            vals = {}
            for code, name, acc_type, field in INVENDUS_ACCOUNTS:
                account = Account.with_company(company).search(
                    [('code', '=', code),
                     ('company_ids', 'in', company.id)], limit=1)
                if account:
                    if account.name != name:
                        account.name = name
                else:
                    account = Account.with_company(company).create({
                        'code': code, 'name': name,
                        'account_type': acc_type,
                        'company_ids': [(4, company.id)],
                    })
                vals[field] = account.id
            if not company.invendus_journal_id:
                journal = self.env['account.journal'].search(
                    [('type', '=', 'general'),
                     ('company_id', '=', company.id)], limit=1)
                if not journal:
                    raise UserError(_(
                        "Aucun journal d'opérations diverses trouvé pour %s.",
                        company.name))
                vals['invendus_journal_id'] = journal.id
            company.write(vals)
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': _("Comptes du schéma invendus créés et configurés."),
            },
        }
