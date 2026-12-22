# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class StockInventoryReport(models.Model):
    _name = 'stock.inventory.report'
    _description = "Rapport d'inventaire"
    _order = 'date desc, id desc'
    _rec_name = 'name'

    name = fields.Char(
        string='Référence', required=True, copy=False, readonly=True,
        default=lambda self: _('Nouveau'),
    )
    date = fields.Datetime(
        string="Date de l'inventaire", required=True,
        default=fields.Datetime.now,
    )
    user_id = fields.Many2one(
        'res.users', string='Réalisé par',
        default=lambda self: self.env.user,
    )
    company_id = fields.Many2one(
        'res.company', string='Société', required=True,
        default=lambda self: self.env.company,
    )
    location_ids = fields.Many2many(
        'stock.location', string='Emplacements',
        compute='_compute_location_ids', store=True,
    )
    note = fields.Char(string='Note')
    excluded_category_ids = fields.Many2many(
        'product.category', string="Catégories à exclure",
        help="Les articles de ces catégories ne sont pas affichés sur le "
             "rapport imprimé (PDF).",
    )
    line_ids = fields.One2many(
        'stock.inventory.report.line', 'report_id', string='Lignes',
    )

    line_count = fields.Integer(compute='_compute_totals', store=True)
    diff_count = fields.Integer(
        string="Lignes avec écart", compute='_compute_totals', store=True,
    )
    total_diff_value = fields.Monetary(
        string="Valeur totale des écarts", compute='_compute_totals',
        store=True, currency_field='currency_id',
    )
    currency_id = fields.Many2one(
        'res.currency', related='company_id.currency_id', readonly=True,
    )

    @api.depends('line_ids.diff_qty', 'line_ids.diff_value')
    def _compute_totals(self):
        for rec in self:
            rec.line_count = len(rec.line_ids)
            rec.diff_count = len(rec.line_ids.filtered(
                lambda l: abs(l.diff_qty) > 0.0001))
            rec.total_diff_value = sum(rec.line_ids.mapped('diff_value'))

    @api.depends('line_ids.location_id')
    def _compute_location_ids(self):
        for rec in self:
            rec.location_ids = rec.line_ids.mapped('location_id')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == _('Nouveau'):
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'stock.inventory.report') or _('Nouveau')
        return super().create(vals_list)

    def action_print_report(self):
        self.ensure_one()
        return self.env.ref(
            'stock_inventory_report.action_report_stock_inventory'
        ).report_action(self)


class StockInventoryReportLine(models.Model):
    _name = 'stock.inventory.report.line'
    _description = "Ligne de rapport d'inventaire"
    _order = 'location_id, product_id'

    report_id = fields.Many2one(
        'stock.inventory.report', string='Rapport', required=True,
        ondelete='cascade', index=True,
    )
    company_id = fields.Many2one(related='report_id.company_id', store=True)
    currency_id = fields.Many2one(related='report_id.currency_id')

    product_id = fields.Many2one(
        'product.product', string='Article', required=True,
    )
    category_id = fields.Many2one(
        'product.category', string='Catégorie',
        related='product_id.categ_id', store=True,
    )
    location_id = fields.Many2one('stock.location', string='Emplacement')
    lot_id = fields.Many2one('stock.lot', string='Lot / N° de série')
    product_uom_id = fields.Many2one('uom.uom', string='UdM')

    theoretical_qty = fields.Float(
        string='Stock théorique', digits='Product Unit of Measure',
    )
    counted_qty = fields.Float(
        string='Quantité comptée', digits='Product Unit of Measure',
    )
    diff_qty = fields.Float(
        string='Écart', digits='Product Unit of Measure',
        compute='_compute_diff', store=True,
    )
    unit_cost = fields.Monetary(
        string='Coût unitaire', currency_field='currency_id',
    )
    theoretical_value = fields.Monetary(
        string="Valeur initiale", currency_field='currency_id',
        compute='_compute_diff', store=True,
    )
    counted_value = fields.Monetary(
        string="Valeur comptée", currency_field='currency_id',
        compute='_compute_diff', store=True,
    )
    diff_value = fields.Monetary(
        string="Valeur de l'écart", currency_field='currency_id',
        compute='_compute_diff', store=True,
    )
    diff_type = fields.Char(
        string="Type d'écart", compute='_compute_diff', store=True,
    )

    @api.depends('theoretical_qty', 'counted_qty', 'unit_cost')
    def _compute_diff(self):
        for line in self:
            line.diff_qty = line.counted_qty - line.theoretical_qty
            line.theoretical_value = line.theoretical_qty * line.unit_cost
            line.counted_value = line.counted_qty * line.unit_cost
            line.diff_value = line.diff_qty * line.unit_cost
            if line.diff_qty < -0.0001:
                line.diff_type = '-'  # manquant
            elif line.diff_qty > 0.0001:
                line.diff_type = '+'  # surplus
            else:
                line.diff_type = ''
