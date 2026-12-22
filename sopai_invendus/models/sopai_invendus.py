# -*- coding: utf-8 -*-
import base64
import io
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .sopai_invendus_account import DESTINATION_LABELS


class SopaiInvendus(models.Model):
    _name = 'sopai.invendus'
    _description = "Comptage des invendus du jour"
    _inherit = ['mail.thread', 'mail.activity.mixin',
                'sopai.invendus.account.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default="/", copy=False, readonly=True, index=True)
    date = fields.Date(string="Date", default=fields.Date.context_today,
                       required=True, tracking=True)
    location_id = fields.Many2one(
        'stock.location', string="Emplacement boutique", required=True,
        default=lambda self: self._default_location(),
        domain="[('usage', '=', 'internal')]", tracking=True)
    state = fields.Selection([
        ('draft', "Brouillon"), ('validated', "Confirmé"), ('cancel', "Annulé")],
        default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('sopai.invendus.line', 'invendus_id',
                               string="Invendus", copy=False)
    validated_by_id = fields.Many2one('res.users', readonly=True, copy=False)
    validation_date = fields.Datetime(readonly=True, copy=False)
    account_move_id = fields.Many2one(
        'account.move', string="Pièce comptable", readonly=True, copy=False,
        help="Pièce OD des écarts d'inventaire, générée manuellement via le "
             "bouton « Générer écritures comptables ».")
    company_id = fields.Many2one('res.company', string="Société",
                                 default=lambda self: self.env.company, required=True)
    has_ecart = fields.Boolean(
        string="Écart à comptabiliser", compute='_compute_has_ecart',
        store=True,
        help="Vrai s'il existe au moins un écart non nul à comptabiliser.")

    _sql_constraints = [
        ('unique_date_location', 'unique(date, location_id, company_id)',
         "Un comptage d'invendus existe déjà pour cette date et cet emplacement."),
    ]

    def _default_location(self):
        wh = self.env.company.boutique_warehouse_id
        return wh.lot_stock_id.id if wh and wh.lot_stock_id else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'sopai.invendus') or '/'
        return super().create(vals_list)

    # --------------------------------------------------------- Génération
    def action_generate(self):
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_("Ce comptage n'est plus en brouillon."))
        if not self.location_id:
            raise UserError(_("Emplacement boutique manquant."))

        allowed = self.company_id.producible_category_ids
        domain = [('type', '=', 'consu')]
        if allowed:
            domain.append(('categ_id', 'in', allowed.ids))
        products = self.env['product.product'].search(domain)

        # Stock ACTUEL en boutique (ce qui est réellement en rayon), pas le
        # stock historique à la date : permet de compter même un jour de
        # retard, sans dépendre d'un comptage la veille (pas de verrou).
        loc = self.location_id
        self.line_ids.unlink()
        vals = []
        for product in products:
            theo = product.with_context(location=loc.id).qty_available
            if theo <= 0:
                continue
            vals.append((0, 0, {
                'product_id': product.id,
                'stock_theorique': theo,
            }))
        if not vals:
            raise UserError(_("Aucun produit avec du stock à inventorier "
                              "dans les catégories autorisées."))
        self.line_ids = vals

    # --------------------------------------------------------- Confirmation
    def action_validate(self):
        """Confirme le comptage : seul l'ÉCART (perte/surplus) est traité
        (mouvement de stock + écriture). Les invendus physiques restent en
        boutique et seront affectés dans « Traiter les invendus »."""
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("Seul un comptage en brouillon peut être "
                                  "confirmé."))
            if not rec.line_ids:
                raise UserError(_("Générez d'abord les invendus."))
            rec._process_ecart()
            rec.write({
                'state': 'validated', 'validated_by_id': self.env.user.id,
                'validation_date': fields.Datetime.now(),
            })
            rec.message_post(body=_("Comptage confirmé par %(u)s.",
                                    u=self.env.user.name))

    @api.depends('line_ids.ecart')
    def _compute_has_ecart(self):
        for rec in self:
            rec.has_ecart = any(
                abs(line.ecart or 0.0) > 0.0001 for line in rec.line_ids)

    def action_generate_account_move(self):
        """Génère (manuellement) la pièce OD des écarts d'inventaire."""
        self.ensure_one()
        if self.state != 'validated':
            raise UserError(_("Confirmez d'abord le comptage."))
        if self.account_move_id:
            raise UserError(_("L'écriture comptable a déjà été générée."))
        move = self._generate_ecart_od()
        if not move:
            raise UserError(_("Aucun écart à comptabiliser."))
        self.account_move_id = move.id
        self.message_post(body=_("Écriture comptable générée par %(u)s.",
                                 u=self.env.user.name))

    def action_view_account_move(self):
        self.ensure_one()
        if not self.account_move_id:
            return False
        return {
            'type': 'ir.actions.act_window', 'name': _("Écriture comptable"),
            'res_model': 'account.move', 'res_id': self.account_move_id.id,
            'view_mode': 'form', 'target': 'current',
        }

    def action_cancel(self):
        for rec in self:
            if rec.state == 'validated':
                raise UserError(_("Un comptage confirmé ne peut pas être annulé "
                                  "(mouvements déjà passés)."))
            rec.write({'state': 'cancel'})

    def action_reset_draft(self):
        for rec in self:
            if rec.state == 'validated':
                raise UserError(_("Un comptage confirmé ne peut pas revenir en "
                                  "brouillon."))
            rec.write({'state': 'draft'})

    # --------------------------------------------------------- Export Excel
    def action_export_xlsx(self):
        self.ensure_one()
        try:
            import xlsxwriter
        except ImportError:
            raise UserError(_("La librairie xlsxwriter n'est pas disponible."))
        output = io.BytesIO()
        wb = xlsxwriter.Workbook(output, {'in_memory': True})
        ws = wb.add_worksheet("Invendus")
        head = wb.add_format({'bold': True, 'bg_color': '#DFE4EA', 'border': 1})
        cell = wb.add_format({'border': 1})
        num = wb.add_format({'border': 1, 'num_format': '#,##0.00'})
        headers = ["Produit", "Catégorie", "Stock théorique",
                   "Invendu physique", "Écart"]
        for col, title in enumerate(headers):
            ws.write(0, col, title, head)
        ws.set_column(0, 1, 30)
        ws.set_column(2, 4, 16)
        row = 1
        for line in self.line_ids:
            ws.write(row, 0, line.product_id.display_name or '', cell)
            ws.write(row, 1, line.category_id.display_name or '', cell)
            ws.write_number(row, 2, line.stock_theorique or 0.0, num)
            ws.write_number(row, 3, line.qty_physique or 0.0, num)
            ws.write_number(row, 4, line.ecart or 0.0, num)
            row += 1
        wb.close()
        attachment = self.env['ir.attachment'].create({
            'name': "%s.xlsx" % (self.name or 'invendus'),
            'type': 'binary',
            'datas': base64.b64encode(output.getvalue()),
            'res_model': self._name, 'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.'
                        'spreadsheetml.sheet',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'new',
        }

    # --------------------------------------------------------- Écart
    def _process_ecart(self):
        """Écart (perte/surplus) : mouvement de stock pour coller au physique
        compté. La perte sort vers l'emplacement écart, le surplus y entre."""
        self.ensure_one()
        src = self.location_id
        picking_type = self.company_id.boutique_warehouse_id.int_type_id
        if not picking_type:
            raise UserError(_("Type de transfert interne boutique introuvable."))
        ecart_loc = self.env.ref('sopai_invendus.location_invendus_ecart',
                                 raise_if_not_found=False)
        loss, surplus = [], []
        for line in self.line_ids:
            if line.ecart > 0:
                loss.append((line.product_id, line.product_uom_id, line.ecart))
            elif line.ecart < 0:
                surplus.append((line.product_id, line.product_uom_id, -line.ecart))
        if ecart_loc and loss:
            self._create_and_validate_picking(src, ecart_loc, loss, picking_type)
        if ecart_loc and surplus:
            self._create_and_validate_picking(ecart_loc, src, surplus, picking_type)

    def _generate_ecart_od(self):
        """Pièce OD des écarts d'inventaire : perte Dr 736190 / Cr 361000
        (inverse si surplus). Valorisation au coût standard."""
        self.ensure_one()
        company = self.company_id
        acc_stock = company.invendus_account_stock_id
        acc_ecart = company.invendus_account_ecart_id or \
            company.invendus_account_variation_id
        pos_label = self.location_id.display_name
        items = []
        for line in self.line_ids:
            if not line.ecart:
                continue
            amount = self._invendus_std_value(
                company, line.product_id, abs(line.ecart))
            debit, credit = (acc_ecart, acc_stock) if line.ecart > 0 \
                else (acc_stock, acc_ecart)
            items.append({
                'debit_account': debit, 'credit_account': credit,
                'amount': amount,
                'label': _("Écart d'inventaire – %s",
                           line.product_id.display_name),
                'analytic': self._invendus_analytic_distribution(
                    destination=DESTINATION_LABELS['ecart'], pos=pos_label,
                    famille=line.category_id.display_name),
            })
        if not items:
            return self.env['account.move']
        return self._invendus_post_od(
            company, self.date, _("Écarts invendus %s", self.name), items)

    def _create_and_validate_picking(self, src, dest, items, picking_type):
        """items : liste de (product, uom, qty)."""
        now = fields.Datetime.now()
        moves = [(0, 0, {
            'product_id': product.id,
            'product_uom_qty': qty,
            'product_uom': uom.id,
            'location_id': src.id,
            'location_dest_id': dest.id,
            'company_id': self.company_id.id,
            'date': now,
        }) for product, uom, qty in items if qty > 0]
        if not moves:
            return
        picking = self.env['stock.picking'].create({
            'picking_type_id': picking_type.id,
            'location_id': src.id,
            'location_dest_id': dest.id,
            'origin': self.name,
            'company_id': self.company_id.id,
            'move_ids': moves,
        })
        picking.action_confirm()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking.with_context(skip_backorder=True, cancel_backorder=True)._action_done()


class SopaiInvendusLine(models.Model):
    _name = 'sopai.invendus.line'
    _description = "Ligne de comptage d'invendus"

    invendus_id = fields.Many2one('sopai.invendus', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', string="Produit", required=True)
    category_id = fields.Many2one('product.category', related='product_id.categ_id',
                                  string="Catégorie", store=True)
    stock_theorique = fields.Float(string="Stock restant (théorique)", readonly=True)
    qty_physique = fields.Float(string="Invendu physique",
                                help="Quantité réellement invendue, comptée en boutique.")
    ecart = fields.Float(string="Écart", compute='_compute_ecart', store=True,
                         help="Stock théorique − invendu physique (perte / vol).")
    product_uom_id = fields.Many2one('uom.uom', related='product_id.uom_id', readonly=True)
    company_id = fields.Many2one(related='invendus_id.company_id', store=True)

    @api.depends('stock_theorique', 'qty_physique')
    def _compute_ecart(self):
        for line in self:
            line.ecart = (line.stock_theorique or 0.0) - (line.qty_physique or 0.0)
