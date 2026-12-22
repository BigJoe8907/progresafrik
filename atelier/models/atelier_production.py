# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AtelierProduction(models.Model):
    _name = 'atelier.production'
    _description = "Fiche de production atelier"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default="/", copy=False, readonly=True, index=True)
    date = fields.Datetime(string="Date", default=lambda self: fields.Datetime.now(),
                           required=True, tracking=True)
    warehouse_id = fields.Many2one('stock.warehouse', string="Atelier",
                                   required=True, tracking=True,
                                   default=lambda self: self._default_atelier())
    responsible_id = fields.Many2one('res.users', string="Responsable",
                                     default=lambda self: self.env.user, tracking=True)
    state = fields.Selection([
        ('draft', "Brouillon"), ('done', "Validée"), ('cancel', "Annulée")],
        default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('atelier.production.line', 'production_id',
                               string="Produits", copy=True)
    picking_id = fields.Many2one('stock.picking', string="Mouvement",
                                 readonly=True, copy=False)
    picking_count = fields.Integer(compute='_compute_picking_count')
    company_id = fields.Many2one('res.company', string="Société",
                                 default=lambda self: self.env.company, required=True)
    allowed_category_ids = fields.Many2many(
        'product.category', compute='_compute_allowed_categories',
        string="Catégories autorisées")
    total_sale_value = fields.Float(
        string="Valeur produite (prix de vente)", digits='Product Price',
        compute='_compute_total_sale_value', store=True,
        help="Somme des quantités produites valorisées au prix de vente.")

    @api.model
    def _default_atelier(self):
        """Atelier où l'utilisateur courant est déclarant de production."""
        wh = self.env['stock.warehouse'].search(
            [('atelier_producer_ids', 'in', self.env.uid)], limit=1)
        return wh.id if wh else False

    @api.depends('warehouse_id', 'company_id',
                 'company_id.producible_category_ids')
    def _compute_allowed_categories(self):
        """Catégories autorisées sur la fiche : d'abord les catégories dont
        l'ATELIER (lien catégorie → atelier, si le module invendus est
        installé) est celui de la fiche → cloisonnement pâtisserie /
        boulangerie. À défaut, repli sur les catégories productibles de la
        société, puis sur toutes."""
        Category = self.env['product.category']
        has_link = 'sopai_atelier_id' in Category._fields
        all_categs = Category.search([])
        for rec in self:
            categs = Category.browse()
            if has_link and rec.warehouse_id:
                categs = Category.search(
                    [('sopai_atelier_id', '=', rec.warehouse_id.id)])
            if categs:
                rec.allowed_category_ids = categs
            else:
                allowed = rec.company_id.producible_category_ids
                rec.allowed_category_ids = allowed if allowed else all_categs

    @api.depends('picking_id')
    def _compute_picking_count(self):
        for rec in self:
            rec.picking_count = 1 if rec.picking_id else 0

    @api.depends('line_ids.sale_value')
    def _compute_total_sale_value(self):
        for rec in self:
            rec.total_sale_value = sum(rec.line_ids.mapped('sale_value'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'atelier.production') or '/'
        return super().create(vals_list)

    def _check_categories(self):
        """Bloque les produits hors des catégories autorisées de l'atelier."""
        self.ensure_one()
        allowed = self.allowed_category_ids
        if not allowed:
            return
        bad = self.line_ids.filtered(
            lambda l: l.product_id.categ_id not in allowed)
        if bad:
            raise UserError(_(
                "Ces produits ne font pas partie des catégories de l'atelier "
                "« %(w)s » : %(p)s",
                w=self.warehouse_id.display_name,
                p=", ".join(bad.mapped('product_id.display_name'))))

    def _create_picking(self):
        self.ensure_one()
        dest = self.warehouse_id.lot_stock_id
        src = self.env.ref('atelier.location_atelier_production',
                           raise_if_not_found=False)
        if not dest or not src:
            raise UserError(_("Emplacements introuvables (stock atelier / "
                              "emplacement de production)."))
        picking_type = self.warehouse_id.int_type_id
        if not picking_type:
            raise UserError(_("Type de transfert interne introuvable pour l'atelier."))
        now = fields.Datetime.now()
        moves = []
        for line in self.line_ids:
            if line.quantity <= 0:
                continue
            moves.append((0, 0, {
                'product_id': line.product_id.id,
                'product_uom_qty': line.quantity,
                'product_uom': line.product_uom_id.id,
                'location_id': src.id,
                'location_dest_id': dest.id,
                'company_id': self.company_id.id,
                'date': now,
            }))
        if not moves:
            raise UserError(_("Ajoutez au moins un produit avec une quantité."))
        picking = self.env['stock.picking'].create({
            'picking_type_id': picking_type.id,
            'location_id': src.id,
            'location_dest_id': dest.id,
            'origin': self.name,
            'scheduled_date': now,
            'company_id': self.company_id.id,
            'move_ids': moves,
        })
        picking.action_confirm()
        return picking

    def _validate_picking(self, picking):
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking.with_context(skip_backorder=True, cancel_backorder=True)._action_done()

    def action_validate(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("Seule une fiche en brouillon peut être validée."))
            if not rec.line_ids:
                raise UserError(_("Ajoutez au moins un produit."))
            rec.warehouse_id._assert_user_allowed('producer')
            rec._check_categories()
            picking = rec._create_picking()
            rec._validate_picking(picking)
            rec.write({'state': 'done', 'picking_id': picking.id})
            rec.message_post(body=_("Production validée par %(u)s — stock atelier "
                                    "mis à jour.", u=self.env.user.name))

    def action_cancel(self):
        for rec in self:
            if rec.state == 'cancel':
                continue
            if rec.state == 'done' and rec.picking_id:
                # Annulation d'une production validée : on reprend du stock
                # atelier les produits fabriqués (retour stock -> production).
                rec.picking_id.atelier_reverse_forced(origin=rec.name)
                rec.message_post(body=_(
                    "Production annulée par %(u)s — stock atelier repris "
                    "(retour de mouvement).", u=self.env.user.name))
            rec.write({'state': 'cancel'})

    def action_reset_draft(self):
        for rec in self:
            if rec.state == 'done':
                raise UserError(_("Une fiche validée ne peut pas revenir en "
                                  "brouillon."))
            rec.write({'state': 'draft'})

    def action_view_picking(self):
        self.ensure_one()
        if not self.picking_id:
            return False
        return {
            'type': 'ir.actions.act_window', 'name': _("Mouvement de stock"),
            'res_model': 'stock.picking', 'res_id': self.picking_id.id,
            'view_mode': 'form', 'target': 'current',
        }


class AtelierProductionLine(models.Model):
    _name = 'atelier.production.line'
    _description = "Ligne de production atelier"

    production_id = fields.Many2one('atelier.production', required=True,
                                    ondelete='cascade')
    product_id = fields.Many2one('product.product', string="Produit", required=True,
                                 domain="[('type', '=', 'consu')]")
    quantity = fields.Float(string="Quantité produite", default=1.0, required=True)
    product_uom_id = fields.Many2one('uom.uom', string="Unité",
                                     related='product_id.uom_id', readonly=True)
    sale_price = fields.Float(
        string="Prix de vente", digits='Product Price',
        compute='_compute_sale_price', store=True, readonly=False,
        precompute=True,
        help="Prix de vente unitaire, repris de la fiche produit au choix du "
             "produit et modifiable sur la ligne.")
    sale_value = fields.Float(
        string="Valeur (prix de vente)", digits='Product Price',
        compute='_compute_sale_value', store=True,
        help="Quantité produite × prix de vente unitaire.")
    company_id = fields.Many2one(related='production_id.company_id', store=True)

    @api.depends('product_id')
    def _compute_sale_price(self):
        for line in self:
            line.sale_price = line.product_id.lst_price

    @api.depends('quantity', 'sale_price')
    def _compute_sale_value(self):
        for line in self:
            line.sale_value = (line.quantity or 0.0) * (line.sale_price or 0.0)
