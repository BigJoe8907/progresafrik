# -*- coding: utf-8 -*-
"""Transformation des invendus (document dédié, menu « Transformation »).

On récupère les invendus présents dans le sous-emplacement « Invendus à
transformer » de l'atelier ; à la validation, ils sont consommés et le produit
résultant (« Transformé en » sur la fiche de l'invendu) est produit avec son
stock, à son prix de vente. Écriture générée : Dr 361300 / Cr 361200.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .sopai_invendus_return import TRANSFO_SUBLOC_NAME


class SopaiInvendusTransformation(models.Model):
    _name = 'sopai.invendus.transformation'
    _description = "Transformation d'invendus"
    _inherit = ['mail.thread', 'mail.activity.mixin',
                'sopai.invendus.account.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default="/", copy=False, readonly=True, index=True)
    date = fields.Datetime(string="Date", default=lambda self: fields.Datetime.now(),
                           readonly=True)
    warehouse_id = fields.Many2one(
        'stock.warehouse', string="Atelier", required=True,
        default=lambda self: self._default_warehouse())
    state = fields.Selection([
        ('draft', "À valider"), ('done', "Transformé"), ('cancel', "Annulé")],
        default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('sopai.invendus.transformation.line',
                               'transformation_id', string="Invendus à transformer",
                               copy=False)
    account_move_id = fields.Many2one('account.move', string="Pièce comptable",
                                      readonly=True, copy=False)
    company_id = fields.Many2one('res.company', string="Société",
                                 default=lambda self: self.env.company, required=True)

    def _default_warehouse(self):
        ateliers = self.env.user.atelier_warehouse_ids
        return ateliers[0].id if ateliers else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'sopai.invendus.transformation') or '/'
        return super().create(vals_list)

    def action_load_invendus_to_transform(self):
        """Charge tous les invendus présents dans le sous-emplacement
        « Invendus à transformer » de l'atelier, à leur quantité disponible."""
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_("Seule une transformation à valider peut être "
                              "remplie."))
        if not self.warehouse_id:
            raise UserError(_("Choisissez d'abord l'atelier."))
        subloc = self._invendus_get_subloc(
            self.warehouse_id.lot_stock_id, TRANSFO_SUBLOC_NAME)
        vals = []
        for product, qty in self.env['stock.quant']._read_group(
                [('location_id', '=', subloc.id), ('quantity', '>', 0)],
                ['product_id'], ['quantity:sum']):
            if not product or qty <= 0:
                continue
            yield_ = product.product_tmpl_id.sopai_transform_yield or 0.0
            vals.append((0, 0, {
                'product_id': product.id, 'quantity': qty,
                'output_qty': qty * yield_ if yield_ else 0.0,
            }))
        if not vals:
            raise UserError(_(
                "Aucun invendu « à transformer » en stock dans l'atelier "
                "« %s ».", self.warehouse_id.display_name))
        self.line_ids = [(5, 0, 0)] + vals
        self.message_post(body=_(
            "%(n)d invendu(s) à transformer chargé(s).", n=len(vals)))

    def action_validate(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("Cette transformation n'est plus à valider."))
            lines = rec.line_ids.filtered(lambda l: l.quantity > 0)
            if not lines:
                raise UserError(_("Aucun invendu à transformer."))
            subloc = rec._invendus_get_subloc(
                rec.warehouse_id.lot_stock_id, TRANSFO_SUBLOC_NAME)
            prod_loc = self.env.ref('atelier.location_atelier_production',
                                    raise_if_not_found=False)
            if not prod_loc:
                raise UserError(_("Emplacement virtuel de production introuvable."))
            lot_stock = rec.warehouse_id.lot_stock_id
            for line in lines:
                available = line.product_id.with_context(
                    location=subloc.id).qty_available
                if line.quantity > available + 0.001:
                    raise UserError(_(
                        "Impossible de transformer %(q).2f × %(p)s : seulement "
                        "%(a).2f en « Invendus à transformer ».",
                        q=line.quantity, p=line.product_id.display_name,
                        a=available))
                if not line.product_id.product_tmpl_id.sopai_transform_product_id:
                    raise UserError(_(
                        "Le produit « %(p)s » n'a pas de « Transformé en » "
                        "défini sur sa fiche.", p=line.product_id.display_name))
                if line.output_qty <= 0:
                    raise UserError(_(
                        "Saisissez la quantité obtenue (ex. nombre de sachets) "
                        "pour « %(p)s ».", p=line.product_id.display_name))
            picking_type = rec.warehouse_id.int_type_id

            # (a) Consommation des invendus : sous-emplacement -> production
            rec._invendus_make_picking(
                picking_type, subloc, prod_loc,
                [(l.product_id, l.product_uom_id, l.quantity) for l in lines],
                origin=rec.name)
            # (b) Production du produit résultant : production -> stock atelier
            out_items = []
            for l in lines:
                out = l.product_id.product_tmpl_id.sopai_transform_product_id
                if l.output_qty > 0:
                    out_items.append((out, out.uom_id, l.output_qty))
            rec._invendus_make_picking(picking_type, prod_loc, lot_stock,
                                       out_items, origin=rec.name)
            rec.write({'state': 'done'})
            rec.message_post(body=_("Transformation validée par %(u)s.",
                                    u=self.env.user.name))

    def action_generate_account_move(self):
        """Génère (manuellement) la pièce OD de la transformation."""
        self.ensure_one()
        if self.state != 'done':
            raise UserError(_("Validez d'abord la transformation."))
        if self.account_move_id:
            raise UserError(_("L'écriture comptable a déjà été générée."))
        lines = self.line_ids.filtered(lambda l: l.quantity > 0)
        move = self._generate_od(lines)
        if not move:
            raise UserError(_("Aucune écriture à générer."))
        self.account_move_id = move.id
        self.message_post(body=_("Écriture comptable générée par %(u)s.",
                                 u=self.env.user.name))

    def _generate_od(self, lines):
        """OD : Dr 361300 (produits transformés issus d'invendus) / Cr 361000.
        Aucune écriture n'est passée en amont (traitement du retour), donc la
        transformation solde directement le stock boutique."""
        self.ensure_one()
        company = self.company_id
        items = [{
            'debit_account': company.invendus_account_transformed_id,
            'credit_account': company.invendus_account_stock_id,
            'amount': self._invendus_std_value(company, l.product_id, l.quantity),
            'label': _("Invendu transformé – %s", l.product_id.display_name),
            'analytic': self._invendus_analytic_distribution(
                destination="Transformation",
                pos=self.warehouse_id.display_name,
                famille=l.product_id.categ_id.display_name),
        } for l in lines]
        return self._invendus_post_od(
            company, fields.Date.context_today(self),
            _("Transformation invendus %s", self.name), items,
            atelier=self.warehouse_id)

    def action_cancel(self):
        for rec in self:
            if rec.state == 'done':
                raise UserError(_("Une transformation validée ne peut pas être "
                                  "annulée."))
            rec.state = 'cancel'

    def action_view_move(self):
        self.ensure_one()
        if not self.account_move_id:
            return False
        return {
            'type': 'ir.actions.act_window', 'name': _("Écriture comptable"),
            'res_model': 'account.move', 'res_id': self.account_move_id.id,
            'view_mode': 'form', 'target': 'current',
        }


class SopaiInvendusTransformationLine(models.Model):
    _name = 'sopai.invendus.transformation.line'
    _description = "Ligne de transformation d'invendus"

    transformation_id = fields.Many2one('sopai.invendus.transformation',
                                        required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', string="Invendu",
                                 required=True, domain="[('type', '=', 'consu')]")
    quantity = fields.Float(string="Quantité à transformer", default=1.0,
                            required=True)
    product_uom_id = fields.Many2one('uom.uom', related='product_id.uom_id',
                                     readonly=True)
    transform_product_id = fields.Many2one(
        'product.product', string="Produit obtenu",
        related='product_id.product_tmpl_id.sopai_transform_product_id',
        readonly=True)
    output_qty = fields.Float(
        string="Quantité obtenue",
        help="Quantité RÉELLE de produit obtenu (ex. nombre de sachets de "
             "pain grillé), à saisir : elle est indépendante de la quantité "
             "transformée (un pain donne plusieurs sachets).")
    output_uom_id = fields.Many2one(
        'uom.uom', related='transform_product_id.uom_id', readonly=True,
        string="Unité obtenue")
    company_id = fields.Many2one(related='transformation_id.company_id', store=True)

    @api.onchange('product_id', 'quantity')
    def _onchange_output_qty(self):
        """Pré-remplit la quantité obtenue avec le rendement du produit
        (simple suggestion : l'atelier saisit la vraie quantité)."""
        for line in self:
            tmpl = line.product_id.product_tmpl_id
            if tmpl.sopai_transform_yield and not line.output_qty:
                line.output_qty = line.quantity * tmpl.sopai_transform_yield
