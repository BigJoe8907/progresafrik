# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class FecImportLog(models.Model):
    _name = 'fec.import.log'
    _description = "Historique des imports FEC"
    _inherit = ['mail.thread']
    _order = 'create_date desc'
    _rec_name = 'name'

    name = fields.Char(
        string="Référence",
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('New'),
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string="Société",
        required=True,
        default=lambda self: self.env.company,
    )
    user_id = fields.Many2one(
        comodel_name='res.users',
        string="Importé par",
        default=lambda self: self.env.user,
        readonly=True,
    )
    import_date = fields.Datetime(
        string="Date d'import",
        default=fields.Datetime.now,
        readonly=True,
    )
    file_name = fields.Char(string="Nom du fichier", readonly=True)
    file_data = fields.Binary(
        string="Fichier source",
        attachment=True,
        readonly=True,
        help="Fichier FEC original conservé pour audit.",
    )

    state = fields.Selection(
        selection=[
            ('draft', "Brouillon"),
            ('done', "Importé"),
            ('cancelled', "Annulé"),
        ],
        string="Statut",
        default='draft',
        readonly=True,
        tracking=True,
    )

    nb_lines_total = fields.Integer(
        string="Lignes traitées", readonly=True,
    )
    nb_moves_created = fields.Integer(
        string="Pièces créées", readonly=True,
    )
    nb_accounts_created = fields.Integer(
        string="Comptes créés", readonly=True,
    )
    nb_partners_created = fields.Integer(
        string="Partenaires créés", readonly=True,
    )
    nb_journals_created = fields.Integer(
        string="Journaux créés", readonly=True,
    )

    move_ids = fields.One2many(
        comodel_name='account.move',
        inverse_name='fec_import_id',
        string="Pièces importées",
    )
    move_count = fields.Integer(
        string="Nb pièces", compute='_compute_move_count',
    )

    notes = fields.Text(string="Rapport / Erreurs", readonly=True)

    @api.depends('move_ids')
    def _compute_move_count(self):
        for rec in self:
            rec.move_count = len(rec.move_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'fec.import.log'
                ) or _('New')
        return super().create(vals_list)

    def action_view_moves(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Pièces importées (%s)", self.name),
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('fec_import_id', '=', self.id)],
            'context': {'create': False},
        }

    def action_cancel_import(self):
        """Annule l'import : passe les pièces en brouillon puis les supprime."""
        self.ensure_one()
        if self.state == 'cancelled':
            raise UserError(_("Cet import est déjà annulé."))

        moves = self.move_ids
        # Repasser en brouillon les pièces validées
        posted = moves.filtered(lambda m: m.state == 'posted')
        if posted:
            posted.button_draft()

        # Supprimer toutes les pièces issues de cet import
        moves.unlink()

        self.write({'state': 'cancelled'})
        return True
