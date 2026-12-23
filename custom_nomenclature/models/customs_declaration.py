# -*- coding: utf-8 -*-
# models/customs_declaration.py

from odoo import models, fields, api, _
from odoo.tools import format_amount


class CustomsDeclaration(models.Model):
    _name = 'customs.declaration'
    _description = 'Déclaration Douanière - Droits & Taxes'
    _order = 'create_date desc'
    _inherit = ['mail.thread', 'mail.activity.mixin']  # Pour le chatter + notifications

    def action_delete(self):
        self.ensure_one()
        if self.state == 'draft':
            return self.unlink()
        else:
            raise models.UserError(_("Vous ne pouvez supprimer une déclaration que si elle est en état 'Brouillon'."))

    # ===================================================================
    # CHAMPS DE BASE
    # ===================================================================
    name = fields.Char(string="Référence", default='Nouveau', readonly=True)

    def write(self, vals):
        res = super(CustomsDeclaration, self).write(vals)
        if 'transport_mode' in vals:
            for rec in self:
                if rec.declaration_type == 'full':
                    # On propage le mode de transport aux déclarations "Ligne" liées
                    # Le lien se fait via purchase_line_ids de la Full et origin_purchase_line_id de la Line
                    linked_line_declarations = self.env['customs.declaration'].search([
                        ('declaration_type', '=', 'line'),
                        ('origin_purchase_line_id', 'in', rec.purchase_line_ids.ids)
                    ])
                    if linked_line_declarations:
                        linked_line_declarations.write({'transport_mode': vals['transport_mode']})
        return res
    incoterm = fields.Selection([
        ('CIF', 'CIF'), ('FOB', 'FOB'), ('EXW', 'EXW')
    ], default='CIF', required=True)

    declaration_type = fields.Selection([
        ('full', 'Déclaration complète (BC)'),
        ('line', 'Déclaration par ligne produit')
    ], string="Type", default='full', readonly=True)

    transport_mode = fields.Selection([
        ('maritime', 'Maritime'),
        ('air', 'Aérien')
    ], string="Mode de transport", default='maritime', required=True)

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

    purchase_order_ids = fields.Many2many(
        'purchase.order',
        string="Bons de commande liés",
        help="Sélectionnez les BC concernés par cette déclaration"
    )

    purchase_line_ids = fields.Many2many(
        'purchase.order.line',
        'customs_declaration_purchase_line_rel',
        'declaration_id', 'line_id',
        string="Lignes produits",
        compute='_compute_purchase_line_ids',
        store=True,
        readonly=False,
        precompute=True
    )

    cif_value = fields.Float(
        string="Valeur CIF (calculée)",
        compute='_compute_cif_value',
        store=True,
        readonly=True,
        digits=(16, 2)
    )

    currency_id = fields.Many2one(
        'res.currency',
        default=lambda self: self.env.company.currency_id
    )

    # ===================================================================
    # TAXES & MONTANTS FIXES
    # ===================================================================
    pcs = fields.Float(compute='_compute_taxes', store=True, string="PCS (0.8%)", digits=(16, 2))
    pc = fields.Float(compute='_compute_taxes', store=True, string="PC (0.5%)", digits=(16, 2))
    rs = fields.Float(compute='_compute_taxes', store=True, string="RS (1%)", digits=(16, 2))
    ps = fields.Float(compute='_compute_taxes', store=True, string="PS (0.2%)", digits=(16, 2))
    dd = fields.Float(compute='_compute_taxes', store=True, string="DD (10%)", digits=(16, 2))
    rau = fields.Float(compute='_compute_taxes', store=True, string="RAU (0.5%)", digits=(16, 2))
    total_preliminary_taxes = fields.Float(compute='_compute_taxes', store=True, digits=(16, 2))
    tax_base = fields.Float(compute='_compute_taxes', store=True, string="Base TVA & AIB", digits=(16, 2))
    tva = fields.Float(compute='_compute_taxes', store=True, string="TVA (18%)", digits=(16, 2))
    aib = fields.Float(compute='_compute_taxes', store=True, string="AIB (1%)", digits=(16, 2))

    pvc = fields.Float(string="PVC", compute='_compute_fixed_costs', store=True, readonly=False, digits=(16, 2))
    tg = fields.Float(string="TG", compute='_compute_fixed_costs', store=True, readonly=False, digits=(16, 2))
    prestation_cad = fields.Float(string="Prestation CAD", compute='_compute_fixed_costs', store=True, readonly=False, digits=(16, 2))
    transport = fields.Float(string="Transport", compute='_compute_fixed_costs', store=True, readonly=False, digits=(16, 2))

    @api.depends('declaration_type', 'transport_mode', 'purchase_order_ids', 'origin_purchase_line_id')
    def _compute_fixed_costs(self):
        for rec in self:
            # Bases selon le mode de transport, définies spécifiquement pour chaque enregistrement
            if rec.transport_mode == 'air':
                base_pvc = 23600
                base_tg = 15500
                base_cad = 214797
                base_transport = 50000
            else:
                # Bases pour le maritime
                base_pvc = 23600
                base_tg = 15500
                base_cad = 327000
                base_transport = 130000

            if rec.declaration_type == 'line' and rec.origin_purchase_line_id:
                # Récupération de toutes les lignes du BC d'origine pour avoir la qté totale
                total_qty = sum(l.product_qty for l in rec.origin_purchase_line_id.order_id.order_line)
                line_qty = rec.origin_purchase_line_id.product_qty
                
                if total_qty > 0:
                    rec.pvc = (base_pvc / total_qty) * line_qty
                    rec.tg = (base_tg / total_qty) * line_qty
                    rec.prestation_cad = (base_cad / total_qty) * line_qty
                    rec.transport = (base_transport / total_qty) * line_qty
                else:
                    rec.pvc = rec.tg = rec.prestation_cad = rec.transport = 0.0
            else:
                # Mode BC complet : on utilise les bases pleines
                rec.pvc = base_pvc
                rec.tg = base_tg
                rec.prestation_cad = base_cad
                rec.transport = base_transport

    @api.onchange('transport_mode')
    def _onchange_transport_mode_frais(self):
        """ Force la mise à jour immédiate des frais lors du changement de mode dans l'interface """
        for rec in self:
            if rec.transport_mode == 'air':
                rec.pvc = 23600 if rec.declaration_type == 'full' else rec.pvc
                rec.tg = 15500 if rec.declaration_type == 'full' else rec.tg
                rec.prestation_cad = 214797 if rec.declaration_type == 'full' else rec.prestation_cad
                rec.transport = 50000 if rec.declaration_type == 'full' else rec.transport
            else:
                # Maritime (valeurs par défaut pour le mode complet)
                rec.pvc = 23600 if rec.declaration_type == 'full' else rec.pvc
                rec.tg = 15500 if rec.declaration_type == 'full' else rec.tg
                rec.prestation_cad = 327000 if rec.declaration_type == 'full' else rec.prestation_cad
                rec.transport = 130000 if rec.declaration_type == 'full' else rec.transport
            
            # Si c'est une déclaration par ligne, on déclenche le re-calcul complet
            if rec.declaration_type == 'line':
                rec._compute_fixed_costs()

    total_duties_taxes = fields.Float(compute='_compute_totals', store=True, digits=(16, 2))
    logistic_cost_approx = fields.Float(
        compute='_compute_totals',
        store=True,
        string="COÛT LOGISTIQUE APPROXIMATIF",
        help="Somme des taxes (PCS, PC, RS, PS, DD, RAU) et frais fixes (PVC, TG, CAD, Transport)",
        digits=(16, 2)
    )
    total_amlbcg = fields.Float(compute='_compute_totals', store=True, string="TOTAL RENDU AML-BCG", digits=(16, 2))

    # ===================================================================
    # PRODUIT & COÛT ACTUEL
    # ===================================================================
    product_id = fields.Many2one(
        'product.product',
        string="Produit concerné",
        compute='_compute_product_from_line',
        store=True,
        readonly=True
    )

    # CORRIGÉ : standard_price est un Float → on ne peut pas faire related=Monetary
    current_unit_cost = fields.Float(
        related='product_id.standard_price',
        string="Prix de revient actuel (brut)",
        readonly=True,
        digits='Product Price'
    )

    current_unit_cost_display = fields.Float(
        compute='_compute_current_unit_cost_display',
        string="Prix de revient actuel",
        readonly=True,
        digits=(16, 2)
    )

    cost_info_message = fields.Html(
        compute='_compute_cost_info_message',
        string="Information coût"
    )

    previous_standard_price = fields.Float(
        string="Ancien prix de revient",
        readonly=True,
        digits='Product Price',
        help="Prix de revient avant la dernière confirmation"
    )

    # ===================================================================
    # SMART BUTTONS : COMPTEURS & ACTIONS
    # ===================================================================
    dedicated_declaration_count = fields.Integer(compute='_compute_declaration_counts')
    full_declaration_count = fields.Integer(compute='_compute_declaration_counts')
    po_count = fields.Integer(compute='_compute_po_count')

    def _compute_po_count(self):
        for rec in self:
            if rec.declaration_type == 'full':
                rec.po_count = len(rec.purchase_order_ids)
            else:
                rec.po_count = 1 if rec.origin_purchase_line_id.order_id else 0

    def _compute_declaration_counts(self):
        for rec in self:
            if rec.declaration_type == 'full':
                rec.dedicated_declaration_count = self.env['customs.declaration'].search_count([
                    ('declaration_type', '=', 'line'),
                    ('origin_purchase_line_id', 'in', rec.purchase_line_ids.ids)
                ]) if rec.purchase_line_ids else 0
                rec.full_declaration_count = 0
            else:
                rec.full_declaration_count = self.env['customs.declaration'].search_count([
                    ('declaration_type', '=', 'full'),
                    ('purchase_line_ids', 'in', rec.origin_purchase_line_id.id)
                ]) if rec.origin_purchase_line_id else 0
                rec.dedicated_declaration_count = 0

    def action_view_dedicated_declarations(self):
        self.ensure_one()
        return {
            'name': _('Déclarations Dédiées'),
            'type': 'ir.actions.act_window',
            'res_model': 'customs.declaration',
            'view_mode': 'list,form',
            'domain': [('declaration_type', '=', 'line'), ('origin_purchase_line_id', 'in', self.purchase_line_ids.ids)],
            'context': {'default_declaration_type': 'line'}
        }

    def action_view_full_declarations(self):
        self.ensure_one()
        return {
            'name': _('Déclarations Complètes'),
            'type': 'ir.actions.act_window',
            'res_model': 'customs.declaration',
            'view_mode': 'list,form',
            'domain': [('declaration_type', '=', 'full'), ('purchase_line_ids', 'in', self.origin_purchase_line_id.id)],
            'context': {'default_declaration_type': 'full'}
        }

    def action_view_linked_purchase_orders(self):
        self.ensure_one()
        if self.declaration_type == 'full':
            domain = [('id', 'in', self.purchase_order_ids.ids)]
        else:
            domain = [('id', '=', self.origin_purchase_line_id.order_id.id)]
        
        return {
            'name': _('Bons de Commande'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'view_mode': 'list,form',
            'domain': domain,
        }

    # ===================================================================
    # COMPUTED FIELDS
    # ===================================================================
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
                # Conversion du sous-total de la ligne vers la devise de la société (FCFA)
                rec.cif_value = line.currency_id._convert(
                    line.price_subtotal, company_currency, rec.env.company, date
                )
            else:
                total_cif = 0.0
                for line in rec.purchase_line_ids:
                    # Conversion du montant HT de chaque ligne sélectionnée vers la devise de la société (FCFA)
                    total_cif += line.currency_id._convert(
                        line.price_subtotal, company_currency, rec.env.company, date
                    )
                rec.cif_value = total_cif

    @api.depends('purchase_order_ids', 'declaration_type')
    def _compute_purchase_line_ids(self):
        for rec in self:
            if rec.declaration_type == 'full':
                # On récupère toutes les lignes des BC sélectionnés
                all_lines = rec.purchase_order_ids.mapped('order_line')
                
                # Si le champ est vide, on initialise avec toutes les lignes
                if not rec.purchase_line_ids:
                    rec.purchase_line_ids = all_lines
                else:
                    # Si le champ n'est pas vide (déjà édité par l'utilisateur),
                    # on n'ajoute que les lignes de BC qui ne seraient pas encore là
                    # (pour préserver les suppressions manuelles faites par l'utilisateur)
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

    # ===================================================================
    # ACTION CONFIRMER → Mise à jour AUTO du prix de revient (arrondi supérieur)
    # ===================================================================
    def action_confirm(self):
        self.ensure_one()

        # 1. Génère la référence
        if self.name == 'Nouveau':
            if self.transport_mode == 'air':
                seq_code = 'customs.declaration.air'
            else:
                seq_code = 'customs.declaration.line' if self.declaration_type == 'line' else 'customs.declaration'
            self.name = self.env['ir.sequence'].next_by_code(seq_code) or '/'

        # 2. Mise à jour du prix de revient (uniquement pour les déclarations PAR LIGNE)
        if self.declaration_type == 'line':
            total_cif = self.cif_value or 1.0
            company_currency = self.env.company.currency_id
            date = self.declaration_date or fields.Date.context_today(self)

            for line in self.purchase_line_ids:
                if line.product_qty > 0:
                    # Calcul du prorata pour cette ligne
                    line_cif = line.currency_id._convert(
                        line.price_subtotal, company_currency, self.env.company, date
                    )
                    # Part du coût pour cette ligne (hors TVA/AIB)
                    line_logistic_share = (line_cif / total_cif) * self.logistic_cost_approx
                    product = line.product_id
                    
                    # Sauvegarde de l'ancien prix avant mise à jour
                    self.previous_standard_price = product.standard_price
                    
                    new_cost = (line_logistic_share + line_cif) / line.product_qty
                    
                    product.standard_price = new_cost
                    
                    formatted_cost = format_amount(self.env, new_cost, company_currency)
                    self.message_post(
                        body=f"Prix de revient mis à jour → <strong>{product.display_name}</strong> = <strong>{formatted_cost}</strong> (Coût rendu incluant frais logistiques)"
                    )
        else:
            self.message_post(
                body="Déclaration globale confirmée. Les prix de revient des produits n'ont pas été modifiés (veuillez utiliser les déclarations dédiées pour cela)."
            )

        self.state = 'confirmed'
        return True

    def action_draft(self):
        self.ensure_one()
        if self.state == 'confirmed':
            if self.declaration_type == 'line' and self.product_id:
                # Restauration de l'ancien prix
                self.product_id.standard_price = self.previous_standard_price
                
                company_currency = self.env.company.currency_id
                formatted_cost = format_amount(self.env, self.previous_standard_price, company_currency)
                self.message_post(
                    body=f"Déclaration remise en brouillon. Prix de revient restauré → <strong>{self.product_id.display_name}</strong> = <strong>{formatted_cost}</strong>"
                )
            
            self.state = 'draft'
        return True