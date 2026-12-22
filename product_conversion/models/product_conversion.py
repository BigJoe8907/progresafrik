# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class ProductConversion(models.Model):
    _name = 'product.conversion'
    _description = "Conversion de produit"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default='/', copy=False,
                       readonly=True, index=True)
    date = fields.Datetime(string="Date", default=fields.Datetime.now,
                           readonly=True)
    warehouse_id = fields.Many2one(
        'stock.warehouse', string="Entrepôt", required=True,
        default=lambda self: self._default_warehouse(),
        help="Entrepôt où la conversion est réalisée (source de la sortie "
             "et destination de l'entrée). Pré-rempli avec l'entrepôt "
             "principal de la société.")
    product_out_id = fields.Many2one(
        'product.product', string="Produit sortant", required=True,
        domain="[('type', '=', 'consu')]",
        help="Produit consommé (ex. sac) : son stock DIMINUE.")
    qty_out = fields.Float(string="Quantité sortante", default=1.0,
                           required=True)
    uom_out_id = fields.Many2one(
        'uom.uom', related='product_out_id.uom_id', string="Unité (sortie)",
        readonly=True)
    product_in_id = fields.Many2one(
        'product.product', string="Produit entrant", required=True,
        domain="[('type', '=', 'consu')]",
        help="Produit obtenu (ex. kg) : son stock AUGMENTE.")
    qty_in = fields.Float(string="Quantité entrante", default=1.0,
                          required=True)
    uom_in_id = fields.Many2one(
        'uom.uom', related='product_in_id.uom_id', string="Unité (entrée)",
        readonly=True)
    state = fields.Selection([
        ('draft', "Brouillon"), ('done', "Convertie"), ('cancel', "Annulée")],
        default='draft', required=True, tracking=True, copy=False)
    picking_out_id = fields.Many2one('stock.picking', string="Sortie",
                                     readonly=True, copy=False)
    picking_in_id = fields.Many2one('stock.picking', string="Entrée",
                                    readonly=True, copy=False)
    picking_count = fields.Integer(compute='_compute_picking_count')
    note = fields.Text(string="Remarques")
    company_id = fields.Many2one('res.company', string="Société",
                                 required=True,
                                 default=lambda self: self.env.company)

    @api.model
    def _default_warehouse(self):
        wh = self.env.user.conversion_warehouse_id
        if wh:
            return wh.id
        return self.env['stock.warehouse'].search(
            [('company_id', '=', self.env.company.id)], limit=1).id

    @api.depends('picking_out_id', 'picking_in_id')
    def _compute_picking_count(self):
        for rec in self:
            rec.picking_count = len(rec.picking_out_id + rec.picking_in_id)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'product.conversion') or '/'
        return super().create(vals_list)

    def _conversion_location(self):
        """Emplacement virtuel (type production) par lequel transitent les
        conversions. Créé à la volée s'il n'existe pas (évite toute
        dépendance à un xmlid de données)."""
        Location = self.env['stock.location'].sudo()
        loc = Location.search([
            ('usage', '=', 'production'),
            ('name', '=', 'Conversion de produits'),
        ], limit=1)
        if not loc:
            loc = Location.create({
                'name': 'Conversion de produits',
                'usage': 'production',
            })
        return loc

    def _make_picking(self, picking_type, src, dest, product, qty, uom):
        """Crée et valide immédiatement un transfert d'un produit."""
        self.ensure_one()
        now = fields.Datetime.now()
        picking = self.env['stock.picking'].create({
            'picking_type_id': picking_type.id,
            'location_id': src.id,
            'location_dest_id': dest.id,
            'origin': self.name,
            'scheduled_date': now,
            'company_id': self.company_id.id,
            'move_ids': [(0, 0, {
                'product_id': product.id,
                'product_uom_qty': qty,
                'product_uom': uom.id,
                'location_id': src.id,
                'location_dest_id': dest.id,
                'company_id': self.company_id.id,
                'date': now,
            })],
        })
        picking.action_confirm()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking.with_context(
            skip_backorder=True, cancel_backorder=True)._action_done()
        return picking

    def action_confirm(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("Cette conversion n'est plus en brouillon."))
            if not rec.product_out_id or not rec.product_in_id:
                raise UserError(_("Choisissez le produit sortant et le "
                                  "produit entrant."))
            if rec.product_out_id == rec.product_in_id:
                raise UserError(_("Le produit entrant doit être différent du "
                                  "produit sortant."))
            if rec.qty_out <= 0 or rec.qty_in <= 0:
                raise UserError(_("Les quantités doivent être supérieures à "
                                  "zéro."))
            wh = rec.warehouse_id
            stock = wh.lot_stock_id
            if not stock:
                raise UserError(_("L'entrepôt n'a pas d'emplacement de stock."))
            picking_type = wh.int_type_id
            if not picking_type:
                raise UserError(_("Type de transfert interne introuvable sur "
                                  "l'entrepôt « %s ».", wh.display_name))
            # Disponibilité du produit sortant
            available = rec.product_out_id.with_context(
                warehouse=wh.id).free_qty
            rounding = rec.product_out_id.uom_id.rounding or 0.01
            if float_compare(rec.qty_out, available,
                             precision_rounding=rounding) > 0:
                raise UserError(_(
                    "Stock insuffisant pour « %(p)s » : demandé %(q).2f, "
                    "disponible %(a).2f dans l'entrepôt « %(w)s ».",
                    p=rec.product_out_id.display_name, q=rec.qty_out,
                    a=available, w=wh.display_name))
            conv = rec._conversion_location()
            # Sortie : stock -> conversion (le produit sortant diminue)
            pick_out = rec._make_picking(
                picking_type, stock, conv,
                rec.product_out_id, rec.qty_out, rec.uom_out_id)
            # Entrée : conversion -> stock (le produit entrant augmente)
            pick_in = rec._make_picking(
                picking_type, conv, stock,
                rec.product_in_id, rec.qty_in, rec.uom_in_id)
            rec.write({'state': 'done',
                       'picking_out_id': pick_out.id,
                       'picking_in_id': pick_in.id})
            rec.message_post(body=_(
                "Conversion validée par %(u)s : %(qo).2f %(po)s → "
                "%(qi).2f %(pi)s.",
                u=self.env.user.name, qo=rec.qty_out,
                po=rec.product_out_id.display_name, qi=rec.qty_in,
                pi=rec.product_in_id.display_name))

    def action_cancel(self):
        for rec in self:
            if rec.state == 'done':
                raise UserError(_("Une conversion réalisée ne peut pas être "
                                  "annulée (mouvements déjà passés)."))
            rec.state = 'cancel'

    def action_view_pickings(self):
        self.ensure_one()
        pickings = self.picking_out_id + self.picking_in_id
        if not pickings:
            return False
        action = {
            'type': 'ir.actions.act_window',
            'name': _("Transferts de conversion"),
            'res_model': 'stock.picking',
            'domain': [('id', 'in', pickings.ids)],
            'view_mode': 'list,form',
            'target': 'current',
        }
        if len(pickings) == 1:
            action.update({'view_mode': 'form', 'res_id': pickings.id})
        return action
