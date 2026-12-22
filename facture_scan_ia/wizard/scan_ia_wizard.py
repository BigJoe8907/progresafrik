# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError


class ScanIaWizard(models.TransientModel):
    _name = 'scan.ia.wizard'
    _description = "Scanner des factures ou des justificatifs (IA)"

    mode = fields.Selection(
        selection=[
            ('in_invoice', "Factures fournisseurs"),
            ('in_refund', "Avoirs fournisseurs"),
            ('expense', "Notes de frais"),
        ],
        string="Creer", required=True, default='in_invoice')
    piece_ids = fields.Many2many(
        'ir.attachment', 'scan_ia_wizard_attachment_rel', 'wizard_id', 'attachment_id',
        string="Fichiers",
        help="Une facture ou un justificatif par fichier (PDF, JPG, PNG, WEBP).")
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company)
    journal_id = fields.Many2one(
        'account.journal', string="Journal",
        domain="[('type', '=', 'purchase'), ('company_id', '=', company_id)]",
        default=lambda self: self._default_journal())
    employee_id = fields.Many2one(
        'hr.employee', string="Employe",
        domain="[('company_id', 'in', (False, company_id))]",
        default=lambda self: self._default_employee())
    payment_mode = fields.Selection(
        selection=[
            ('own_account', "Employe (a rembourser)"),
            ('company_account', "Societe"),
        ],
        string="Paye par", default='own_account')

    @api.model
    def _default_journal(self):
        if self.env.context.get('default_mode') == 'expense' \
                or not self.env.user.has_group('account.group_account_invoice'):
            return False
        return self.env['account.journal'].search([
            ('type', '=', 'purchase'),
            ('company_id', '=', self.env.company.id),
        ], limit=1)

    @api.model
    def _default_employee(self):
        # Pas de hr.expense._default_employee_id() : il leve une erreur pour un
        # utilisateur sans fiche employe, ce qui bloquerait aussi l'ouverture
        # de l'assistant en mode factures.
        return self.env.user.employee_id

    def action_scanner(self):
        self.ensure_one()
        if not self.piece_ids:
            raise UserError(self.env._("Deposez au moins un fichier."))
        if self.mode == 'expense':
            if not self.employee_id:
                raise UserError(self.env._("Choisissez l'employe concerne."))
            enregistrements = self.env['hr.expense']._scan_ia_creer_depuis_pieces(
                self.piece_ids, self.employee_id, self.payment_mode)
        else:
            if not self.env.user.has_group('account.group_account_invoice'):
                raise UserError(self.env._(
                    "Seuls les utilisateurs de la facturation peuvent creer des "
                    "factures fournisseurs."))
            enregistrements = self.env['account.move']._scan_ia_creer_depuis_pieces(
                self.piece_ids, self.mode, self.journal_id)
        return enregistrements._scan_ia_action_ouvrir()
