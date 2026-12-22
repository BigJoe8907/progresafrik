from odoo import models, fields, api
from odoo.exceptions import UserError


class AccountFundTransfer(models.Model):
    _name = 'account.fund.transfer'
    _description = 'Transfert de fond'
    _order = 'date desc'

    name = fields.Char('Référence', default='Nouveau', readonly=True, copy=False)
    date = fields.Date(required=True, default=fields.Date.today)

    journal_from_id = fields.Many2one(
        'account.journal',
        string="De",
        required=True,
        domain="[('type','in',('bank','cash'))]"
    )
    journal_from_type = fields.Selection(related='journal_from_id.type', string="Type Journal Départ")

    journal_to_id = fields.Many2one(
        'account.journal',
        string="Vers",
        required=True,
        domain="[('type','in',('bank','cash'))]"
    )
    journal_to_type = fields.Selection(related='journal_to_id.type', string="Type Journal Arrivée")

    is_bank_transfer = fields.Boolean(string="Virement")

    amount = fields.Float(required=True)
    
    is_check = fields.Boolean(string="Chèque")
    check_number = fields.Char(string="Numéro de chèque")

    move_id = fields.Many2one('account.move', readonly=True)
    move_to_id = fields.Many2one('account.move', readonly=True)
    state = fields.Selection([
        ('draft', 'Brouillon'),
        ('posted', 'Validé')
    ], default='draft')

    company_id = fields.Many2one(
        'res.company',
        default=lambda self: self.env.company,
        required=True
    )
    

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == 'Nouveau':
                seq = self.env['ir.sequence'].next_by_code('account.fund.transfer')
                vals['name'] = seq or 'Nouveau'
        return super(AccountFundTransfer, self).create(vals_list)

    def _get_journal_account(self, journal, method_type):
        """
        Get the correct account from the journal based on the method type (inbound/outbound).
        Returns the specific payment account if set, otherwise the default journal account.
        """
        payment_lines = journal.inbound_payment_method_line_ids if method_type == 'inbound' else journal.outbound_payment_method_line_ids
        
        # Find first payment method line with a specific account set
        for line in payment_lines:
            if line.payment_account_id:
                return line.payment_account_id
        
        return journal.default_account_id

    def action_validate(self):

        for rec in self:

            if rec.journal_from_id == rec.journal_to_id:
                raise UserError("Les journaux doivent être différents")

            if rec.is_check and rec.journal_from_id.type != 'bank':
                raise UserError("L'option Chèque n'est disponible que si le journal de départ est une banque.")

            if rec.is_check and rec.is_bank_transfer:
                raise UserError("Vous ne pouvez pas sélectionner à la fois Chèque et Virement.")

            if rec.is_bank_transfer and (rec.journal_from_id.type != 'bank' or rec.journal_to_id.type != 'bank'):
                raise UserError("L'option Virement n'est disponible que pour les transferts banque à banque.")

            transfer_account = self.env['account.account'].search(
                [
                    ('code', '=', '58500000'),
                    ('company_ids', 'in', rec.company_id.id)
                ],
                limit=1
            )


            if not transfer_account:
                raise UserError("Compte 58500000 introuvable")

            amount = rec.amount

            def line_vals(account_id, debit=0.0, credit=0.0):
                base_label = ''
                if debit and float(debit) > 0:
                    base_label = 'Reception de fond'
                elif credit and float(credit) > 0:
                    base_label = 'Transfert de fond'
                
                label = base_label
                if base_label:
                    if rec.is_check:
                        label = f"{base_label} par cheque (Numéro de chèque : {rec.check_number or ''})"
                    elif rec.is_bank_transfer:
                        label = f"{base_label} par virement"

                return {
                    'account_id': account_id,
                    'debit': debit,
                    'credit': credit,
                    'name': label,
                }

            # Resolve accounts
            # Source (From) -> Credit -> Outbound
            account_from = self._get_journal_account(rec.journal_from_id, 'outbound')
            # Destination (To) -> Debit -> Inbound
            account_to = self._get_journal_account(rec.journal_to_id, 'inbound')

            # Create separate moves: one in source journal, one in destination journal
            # Move in source journal: credit source account, debit transfer (transit)
            move_from_lines = [
                (0, 0, line_vals(account_from.id, credit=amount)),
                (0, 0, line_vals(transfer_account.id, debit=amount)),
            ]

            move_from = self.env['account.move'].create({
                'date': rec.date,
                'journal_id': rec.journal_from_id.id,
                'move_type': 'entry',
                'line_ids': move_from_lines,
                'ref': f"Transfert {rec.name}",
            })

            # Move in destination journal: credit transfer (transit), debit destination account
            move_to_lines = [
                (0, 0, line_vals(transfer_account.id, credit=amount)),
                (0, 0, line_vals(account_to.id, debit=amount)),
            ]

            move_to = self.env['account.move'].create({
                'date': rec.date,
                'journal_id': rec.journal_to_id.id,
                'move_type': 'entry',
                'line_ids': move_to_lines,
                'ref': f"Transfert {rec.name}",
            })

            # Post both moves
            move_from.action_post()
            move_to.action_post()

            # Keep references to both moves
            rec.move_id = move_from.id
            rec.move_to_id = move_to.id
            rec.state = 'posted'
