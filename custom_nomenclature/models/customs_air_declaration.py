# -*- coding: utf-8 -*-
# models/customs_declaration_air.py

from odoo import models, fields, api, _
from odoo.tools import format_amount
import math


class CustomsDeclarationAir(models.Model):
    _name = 'customs.declaration.air'
    _description = 'Déclaration Douanière - Voie Aérienne'
    _order = 'create_date desc'
    _inherit = ['mail.thread', 'mail.activity.mixin']

    # === BASE ===
    name = fields.Char(string="Référence", default='Nouveau', readonly=True)
    incoterm = fields.Selection([
        ('CIF', 'CIF'), ('FOB', 'FOB'), ('EXW', 'EXW')
    ], default='CIF', required=True)

    declaration_type = fields.Selection([
        ('full', 'Déclaration complète (BC)'),
        ('line', 'Déclaration par ligne produit')
    ], string="Type", default='full', readonly=True)

    state = fields.Selection([
        ('draft', 'Brouillon'),
        ('confirmed', 'Confirmé')
    ], string="Statut", default='draft', readonly=True, tracking=True)

    declaration_date = fields.Date(
        string="Date de déclaration",
        default=fields.Date.context_today,
        required=True,
        help="Date utilisée pour le taux de change"
    )

    origin_purchase_line_id = fields.Many2one(
        'purchase.order.line',
        string="Ligne produit d'origine",
        readonly=True
    )

    # === LIENS ===
    purchase_order_ids = fields.Many2many(
        'purchase.order',
        string="Bons de commande liés"
    )

    purchase_line_ids = fields.Many2many(
        'purchase.order.line',
        'customs_declaration_air_purchase_line_rel',
        'declaration_id', 'line_id',
        string="Lignes produits",
        compute='_compute_purchase_line_ids',
        store=True,
        readonly=False,
        precompute=True
    )

    cif_value = fields.Monetary(
        string="Valeur CIF (calculée)",
        compute='_compute_cif_value',
        store=True,
        readonly=True
    )

    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)

    # === TAXES ===
    pcs = fields.Monetary(compute='_compute_taxes', store=True, string="PCS (0.8%)")
    pc = fields.Monetary(compute='_compute_taxes', store=True, string="PC (0.5%)")
    rs = fields.Monetary(compute='_compute_taxes', store=True, string="RS (1%)")
    ps = fields.Monetary(compute='_compute_taxes', store=True, string="PS (0.2%)")
    dd = fields.Monetary(compute='_compute_taxes', store=True, string="DD (10%)")
    rau = fields.Monetary(compute='_compute_taxes', store=True, string="RAU (0.5%)")
    total_preliminary_taxes = fields.Monetary(compute='_compute_taxes', store=True)
    tax_base = fields.Monetary(compute='_compute_taxes', store=True, string="Base TVA & AIB")
    tva = fields.Monetary(compute='_compute_taxes', store=True, string="TVA (18%)")
    aib = fields.Monetary(compute='_compute_taxes', store=True, string="AIB (1%)")

    # === MONTANTS FIXES AÉRIEN ===
    pvc = fields.Monetary(string="PVC", compute='_compute_fixed_costs', store=True, readonly=False)
    tg = fields.Monetary(string="TG", compute='_compute_fixed_costs', store=True, readonly=False)
    prestation_cad = fields.Monetary(string="Prestation CAD", compute='_compute_fixed_costs', store=True, readonly=False)
    transport = fields.Monetary(string="Transport", compute='_compute_fixed_costs', store=True, readonly=False)

    @api.depends('declaration_type', 'purchase_order_ids', 'origin_purchase_line_id')
    def _compute_fixed_costs(self):
        # Bases pour l'aérien
        BASE_PVC = 23600
        BASE_TG = 15500
        BASE_CAD = 214797
        BASE_TRANSPORT = 50000

        for rec in self:
            if rec.declaration_type == 'line' and rec.origin_purchase_line_id:
                # Récupération de toutes les lignes du BC d'origine pour avoir la qté totale
                total_qty = sum(l.product_qty for l in rec.origin_purchase_line_id.order_id.order_line)
                line_qty = rec.origin_purchase_line_id.product_qty
                
                if total_qty > 0:
                    rec.pvc = (BASE_PVC / total_qty) * line_qty
                    rec.tg = (BASE_TG / total_qty) * line_qty
                    rec.prestation_cad = (BASE_CAD / total_qty) * line_qty
                    rec.transport = (BASE_TRANSPORT / total_qty) * line_qty
                else:
                    rec.pvc = rec.tg = rec.prestation_cad = rec.transport = 0.0
            else:
                # Mode BC complet : on garde les bases
                rec.pvc = BASE_PVC
                rec.tg = BASE_TG
                rec.prestation_cad = BASE_CAD
                rec.transport = BASE_TRANSPORT

    total_duties_taxes = fields.Monetary(compute='_compute_totals', store=True)
    logistic_cost_approx = fields.Monetary(
        compute='_compute_totals',
        store=True,
        string="COÛT LOGISTIQUE APPROXIMATIF",
        help="Somme des taxes (PCS, PC, RS, PS, DD, RAU) et frais fixes (PVC, TG, CAD, Transport)"
    )
    total_amlbcg = fields.Monetary(compute='_compute_totals', store=True, string="TOTAL RENDU AML-BCG")

    product_id = fields.Many2one('product.product', compute='_compute_product_from_line', store=True, readonly=True)

    # === PRIX DE REVIENT ACTUEL (comme dans la version maritime) ===
    current_unit_cost = fields.Float(
        related='product_id.standard_price',
        string="Prix de revient actuel (brut)",
        readonly=True,
        digits='Product Price'
    )

    current_unit_cost_display = fields.Monetary(
        compute='_compute_current_unit_cost_display',
        string="Prix de revient actuel",
        currency_field='currency_id',
        readonly=True
    )

    cost_info_message = fields.Html(
        compute='_compute_cost_info_message',
        string="Information coût"
    )

    @api.depends('current_unit_cost')
    def _compute_current_unit_cost_display(self):
        for rec in self:
            rec.current_unit_cost_display = rec.current_unit_cost

    @api.depends('declaration_type', 'product_id')
    def _compute_cost_info_message(self):
        for rec in self:
            if rec.declaration_type == 'line' and rec.product_id:
                rec.cost_info_message = False
            else:
                rec.cost_info_message = """
                <div class="alert alert-info">
                    <i class="fa fa-info-circle"></i> 
                    Déclaration complète : plusieurs produits concernés
                </div>
                """

    # === COMPUTED ===
    @api.depends('origin_purchase_line_id', 'declaration_type')
    def _compute_product_from_line(self):
        for rec in self:
            rec.product_id = rec.origin_purchase_line_id.product_id if rec.declaration_type == 'line' and rec.origin_purchase_line_id else False

    @api.depends('purchase_line_ids', 'origin_purchase_line_id', 'declaration_type', 'declaration_date')
    def _compute_cif_value(self):
        for rec in self:
            company_currency = rec.env.company.currency_id
            date = rec.declaration_date or fields.Date.context_today(rec)

            if rec.declaration_type == 'line' and rec.origin_purchase_line_id:
                line = rec.origin_purchase_line_id
                rec.cif_value = line.currency_id._convert(
                    line.price_subtotal, company_currency, rec.env.company, date
                )
            else:
                total_cif = 0.0
                for line in rec.purchase_line_ids:
                    total_cif += line.currency_id._convert(
                        line.price_subtotal, company_currency, rec.env.company, date
                    )
                rec.cif_value = total_cif

    @api.depends('purchase_order_ids', 'declaration_type')
    def _compute_purchase_line_ids(self):
        for rec in self:
            if rec.declaration_type == 'full':
                all_lines = rec.purchase_order_ids.mapped('order_line')
                if not rec.purchase_line_ids:
                    rec.purchase_line_ids = all_lines
                else:
                    existing_lines = rec.purchase_line_ids
                    lines_to_add = all_lines - existing_lines
                    if lines_to_add:
                        rec.purchase_line_ids = existing_lines | lines_to_add
            else:
                # Mode line : une seule ligne
                rec.purchase_line_ids = rec.origin_purchase_line_id


    @api.depends('cif_value')
    def _compute_taxes(self):
        for rec in self:
            v = rec.cif_value or 0.0
            rec.pcs = v * 0.008
            rec.pc = v * 0.005
            rec.rs = v * 0.01
            rec.ps = v * 0.002
            rec.dd = v * 0.10
            rec.rau = v * 0.005
            rec.total_preliminary_taxes = rec.pcs + rec.pc + rec.rs + rec.ps + rec.dd + rec.rau
            rec.tax_base = v + rec.total_preliminary_taxes
            rec.tva = rec.tax_base * 0.18
            rec.aib = rec.tax_base * 0.01

    @api.depends('cif_value', 'total_preliminary_taxes', 'tva', 'aib', 'pvc', 'tg', 'prestation_cad', 'transport')
    def _compute_totals(self):
        for rec in self:
            rec.total_duties_taxes = (
                rec.total_preliminary_taxes + rec.tva + rec.aib +
                rec.pvc + rec.tg + rec.prestation_cad + rec.transport
            )
            rec.logistic_cost_approx = (
                rec.total_preliminary_taxes +
                rec.pvc + rec.tg + rec.prestation_cad + rec.transport
            )
            rec.total_amlbcg = rec.cif_value + rec.total_duties_taxes

    # === CONFIRMER + MISE À JOUR PRIX DE REVIENT ===
    def action_confirm(self):
        self.ensure_one()
        if self.name == 'Nouveau':
            self.name = self.env['ir.sequence'].next_by_code('customs.declaration.air') or '/'

        # Mise à jour du prix de revient (au prorata de la valeur CIF, hors TVA/AIB)
        total_cif = self.cif_value or 1.0
        company_currency = self.env.company.currency_id
        date = self.declaration_date or fields.Date.context_today(self)

        for line in self.purchase_line_ids:
            if line.product_qty > 0:
                # Calcul du prorata pour cette ligne
                line_cif = line.currency_id._convert(
                    line.price_subtotal, company_currency, self.env.company, date
                )
                line_logistic_share = (line_cif / total_cif) * self.logistic_cost_approx
                product = line.product_id
                new_cost = math.ceil((line_logistic_share / line.product_qty) + product.standard_price)
                
                product.standard_price = new_cost

        # Message informatif dans le chatter
        if self.declaration_type == 'line':
            product = self.purchase_line_ids[0].product_id
            formatted_cost = format_amount(self.env, product.standard_price, self.currency_id)
            self.message_post(body=f"Prix de revient aérien mis à jour → <strong>{product.display_name}</strong> = <strong>{formatted_cost}</strong> (prorata logistique hors TVA/AIB)")
        else:
            self.message_post(body=f"Prix de revient aérien mis à jour pour {len(self.purchase_line_ids)} produits (Prorata logistique hors TVA/AIB).")

        self.state = 'confirmed'
        return True