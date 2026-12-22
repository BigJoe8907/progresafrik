# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_is_zero

BOUTIQUE_ACTIVITY = "Réception production à valider"


class ProductionDelivery(models.Model):
    _name = 'production.delivery'
    _description = "Bon de livraison production → boutique"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default="/", copy=False, readonly=True, index=True)
    date = fields.Datetime(string="Date", default=lambda self: fields.Datetime.now(),
                           required=True, tracking=True)
    source_warehouse_id = fields.Many2one(
        'stock.warehouse', string="Atelier (émetteur)", required=True, tracking=True,
        domain="[('id', '!=', boutique_warehouse_id)]",
        default=lambda self: self._default_source_warehouse())
    boutique_warehouse_id = fields.Many2one(
        'stock.warehouse', string="Boutique (destination)", required=True, tracking=True,
        default=lambda self: self.env.company.boutique_warehouse_id)
    state = fields.Selection([
        ('draft', "Brouillon"), ('sent', "Envoyée"),
        ('received', "Reçue"), ('refused', "Refusée"), ('cancel', "Annulée")],
        default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('production.delivery.line', 'delivery_id',
                               string="Produits", copy=True)
    picking_id = fields.Many2one('stock.picking', string="Transfert", readonly=True, copy=False)
    picking_count = fields.Integer(compute='_compute_picking_count')
    return_ids = fields.One2many('production.delivery.return', 'delivery_id',
                                 string="Retours d'écart", copy=False)
    return_count = fields.Integer(compute='_compute_return_count')
    sent_by_id = fields.Many2one('res.users', string="Envoyée par", readonly=True, copy=False)
    sent_date = fields.Datetime(string="Date d'envoi", readonly=True, copy=False)
    received_by_id = fields.Many2one('res.users', string="Reçue par", readonly=True, copy=False)
    reception_date = fields.Datetime(string="Date de réception", readonly=True, copy=False)
    refusal_reason = fields.Text(string="Motif du refus", readonly=True, copy=False)
    company_id = fields.Many2one('res.company', string="Société",
                                 default=lambda self: self.env.company, required=True)
    allowed_category_ids = fields.Many2many(
        'product.category', compute='_compute_allowed_categories',
        string="Catégories autorisées")
    is_atelier_worker = fields.Boolean(
        compute='_compute_is_atelier_worker',
        help="Vrai si l'utilisateur courant est rattaché à un atelier "
             "(déclarant / expéditeur) : on lui masque la réception boutique.")
    total_sale_value = fields.Float(
        string="Valeur envoyée (prix de vente)", digits='Product Price',
        compute='_compute_sale_totals', store=True,
        help="Somme des quantités envoyées valorisées au prix de vente. "
             "Masquée à la boutique tant que la réception est à l'aveugle.")
    total_received_value = fields.Float(
        string="Valeur reçue (prix de vente)", digits='Product Price',
        compute='_compute_sale_totals', store=True,
        help="Somme des quantités physiquement reçues valorisées au prix de "
             "vente.")
    can_see_sent_qty = fields.Boolean(
        compute='_compute_can_see_sent_qty',
        help="RÉCEPTION À L'AVEUGLE : tant que le bon n'est pas réceptionné, "
             "seuls l'atelier émetteur (déclarants / expéditeurs, auteur du "
             "bon) et l'administrateur voient les quantités envoyées. La "
             "boutique saisit ce qu'elle a physiquement reçu ; les écarts sont "
             "générés par le système.")

    @api.model
    def _default_source_warehouse(self):
        """Atelier où l'utilisateur courant est expéditeur."""
        wh = self.env['stock.warehouse'].search(
            [('atelier_sender_ids', 'in', self.env.uid)], limit=1)
        return wh.id if wh else False

    @api.depends_context('uid')
    def _compute_is_atelier_worker(self):
        ateliers = self.env['stock.warehouse'].search([
            '|', ('atelier_producer_ids', 'in', self.env.uid),
            ('atelier_sender_ids', 'in', self.env.uid)])
        val = bool(ateliers)
        for rec in self:
            rec.is_atelier_worker = val

    @api.depends_context('uid')
    @api.depends('state', 'source_warehouse_id', 'sent_by_id', 'create_uid')
    def _compute_can_see_sent_qty(self):
        """Réception à l'aveugle : les quantités envoyées restent invisibles à
        la boutique jusqu'à la réception. L'atelier émetteur (et l'auteur du
        bon, pour pouvoir le saisir) les voit toujours."""
        user = self.env.user
        is_admin = user.has_group('base.group_system')
        for rec in self:
            wh = rec.source_warehouse_id
            atelier_side = (
                not rec.id or is_admin
                or user in (wh.atelier_producer_ids | wh.atelier_sender_ids)
                or user in (rec.sent_by_id | rec.create_uid))
            rec.can_see_sent_qty = atelier_side \
                or rec.state in ('received', 'refused', 'cancel')

    @api.depends('company_id', 'company_id.producible_category_ids')
    def _compute_allowed_categories(self):
        all_categs = self.env['product.category'].search([])
        for rec in self:
            allowed = rec.company_id.producible_category_ids
            rec.allowed_category_ids = allowed if allowed else all_categs

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'production.delivery') or '/'
        return super().create(vals_list)

    @api.depends('picking_id')
    def _compute_picking_count(self):
        for rec in self:
            rec.picking_count = 1 if rec.picking_id else 0

    @api.depends('return_ids')
    def _compute_return_count(self):
        for rec in self:
            rec.return_count = len(rec.return_ids)

    @api.depends('line_ids.sale_value', 'line_ids.received_value')
    def _compute_sale_totals(self):
        for rec in self:
            rec.total_sale_value = sum(rec.line_ids.mapped('sale_value'))
            rec.total_received_value = sum(rec.line_ids.mapped('received_value'))

    def action_view_returns(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _("Retours d'écart"),
            'res_model': 'production.delivery.return',
            'view_mode': 'list,form',
            'domain': [('delivery_id', '=', self.id)],
            'target': 'current',
        }

    # ----------------------------------------------------------- Stock
    def _create_picking(self):
        self.ensure_one()
        src = self.source_warehouse_id.lot_stock_id
        dest = self.boutique_warehouse_id.lot_stock_id
        if not src or not dest:
            raise UserError(_("Emplacements de stock source/destination introuvables."))
        picking_type = self.source_warehouse_id.int_type_id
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

    def _validate_picking(self):
        """Valide le transfert avec la QUANTITÉ REÇUE saisie par la boutique
        (le reste, non reçu, est annulé)."""
        self.ensure_one()
        picking = self.picking_id
        if not picking or picking.state in ('done', 'cancel'):
            return
        received = {}
        for line in self.line_ids:
            received[line.product_id.id] = received.get(line.product_id.id, 0.0) \
                + (line.received_qty or 0.0)
        for move in picking.move_ids:
            move.quantity = received.get(move.product_id.id, move.product_uom_qty)
            move.picked = True
        picking.with_context(skip_backorder=True, cancel_backorder=True)._action_done()

    # ----------------------------------------------------------- Workflow
    def _check_categories(self):
        """Bloque les produits hors des catégories transférables autorisées."""
        self.ensure_one()
        allowed = self.company_id.producible_category_ids
        if not allowed:
            return
        bad = self.line_ids.filtered(lambda l: l.product_id.categ_id not in allowed)
        if bad:
            raise UserError(_(
                "Ces produits ne font pas partie des catégories transférables "
                "autorisées : %s", ", ".join(bad.mapped('product_id.display_name'))))

    def action_send(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("Seul un bon en brouillon peut être envoyé."))
            if not rec.line_ids:
                raise UserError(_("Ajoutez au moins un produit."))
            if not rec.boutique_warehouse_id:
                raise UserError(_("Configurez l'entrepôt boutique "
                                  "(Réglages > Inventaire)."))
            rec.source_warehouse_id._assert_user_allowed('sender')
            rec._check_categories()
            picking = rec._create_picking()
            # Réception À L'AVEUGLE : aucune quantité pré-remplie, la boutique
            # saisit ce qu'elle a physiquement reçu.
            rec.line_ids.write({'received_qty': 0.0})
            rec.write({
                'state': 'sent', 'picking_id': picking.id,
                'sent_by_id': self.env.user.id, 'sent_date': fields.Datetime.now(),
            })
            rec._notify_boutique()
            rec.message_post(body=_("Livraison envoyée à la boutique par %(u)s.",
                                    u=self.env.user.name))

    def _create_return_for_ecart(self):
        """Écarts entre l'envoi de l'atelier et le comptage physique de la
        boutique : crée une opération d'écart à confirmer par l'atelier.
        Écart positif = manque (resté au stock de l'atelier) ; négatif =
        surplus (la boutique a compté plus que l'atelier n'a déclaré)."""
        self.ensure_one()
        ecart_lines = self.line_ids.filtered(
            lambda l: not float_is_zero(
                (l.quantity or 0.0) - (l.received_qty or 0.0),
                precision_rounding=l.product_id.uom_id.rounding))
        if not ecart_lines:
            return False
        ret = self.env['production.delivery.return'].create({
            'delivery_id': self.id,
            'source_warehouse_id': self.source_warehouse_id.id,
            'boutique_warehouse_id': self.boutique_warehouse_id.id,
            'line_ids': [(0, 0, {
                'product_id': l.product_id.id,
                'quantity_sent': l.quantity,
                'quantity_received': l.received_qty,
                'quantity': l.quantity - l.received_qty,
            }) for l in ecart_lines],
        })
        ret._notify_atelier()
        self.message_post(body=_(
            "Écart de réception : retour %(r)s créé, à confirmer par l'atelier.",
            r=ret.name))
        return ret

    def action_confirm_reception(self):
        for rec in self:
            if rec.state != 'sent':
                raise UserError(_("Seul un bon envoyé peut être réceptionné."))
            rec.boutique_warehouse_id._assert_user_allowed('receiver')
            if all((line.received_qty or 0.0) <= 0 for line in rec.line_ids):
                raise UserError(_(
                    "Saisissez les quantités physiquement reçues avant de "
                    "valider. Si rien n'a été reçu, utilisez « Refuser la "
                    "réception »."))
            rec._validate_picking()
            rec.write({
                'state': 'received', 'received_by_id': self.env.user.id,
                'reception_date': fields.Datetime.now(),
            })
            rec._close_activities()
            rec._create_return_for_ecart()
            rec.message_post(body=_("Réception VALIDÉE par %(u)s.", u=self.env.user.name))

    def action_refuse_reception(self):
        self.ensure_one()
        if self.state != 'sent':
            raise UserError(_("Seul un bon envoyé peut être refusé."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Refuser la réception"),
            'res_model': 'production.delivery.refuse.wizard',
            'view_mode': 'form', 'target': 'new',
            'context': {'default_delivery_id': self.id},
        }

    def _do_refuse(self, reason):
        self.ensure_one()
        if self.state != 'sent':
            raise UserError(_("Seul un bon envoyé peut être refusé."))
        if self.picking_id and self.picking_id.state not in ('done', 'cancel'):
            self.picking_id.action_cancel()
        self.write({'state': 'refused', 'refusal_reason': reason})
        self._close_activities(feedback=_("Réception refusée."))
        if self.sent_by_id:
            self.activity_schedule(
                'mail.mail_activity_data_todo', user_id=self.sent_by_id.id,
                summary=_("Livraison refusée : %s", self.name),
                note=_("La boutique a REFUSÉ la réception de « %(n)s ».\n"
                       "Motif : %(r)s", n=self.name, r=reason))
        self.message_post(body=_("Réception REFUSÉE par %(u)s. Motif : %(r)s",
                                 u=self.env.user.name, r=reason))

    def action_cancel(self):
        for rec in self:
            if rec.state == 'cancel':
                continue
            if rec.picking_id and rec.picking_id.state == 'done':
                # Livraison déjà validée : on ramène les produits de la
                # boutique vers l'atelier (retour destination -> source).
                rec.picking_id.atelier_reverse_forced(origin=rec.name)
                rec.message_post(body=_(
                    "Bon annulé par %(u)s — produits repris de la boutique "
                    "vers l'atelier (retour).", u=self.env.user.name))
            elif rec.picking_id and rec.picking_id.state not in ('done', 'cancel'):
                rec.picking_id.action_cancel()
            rec.write({'state': 'cancel'})
            rec._close_activities(feedback=_("Bon annulé."))

    def action_reset_draft(self):
        for rec in self:
            if rec.state == 'received':
                raise UserError(_("Un bon reçu ne peut pas revenir en brouillon."))
            rec.write({'state': 'draft'})

    def action_load_atelier_stock(self):
        """Charge dans la livraison TOUS les produits ayant du stock (produits)
        dans l'atelier émetteur, à leur quantité disponible : tout ce qui a été
        produit doit être envoyé à la boutique."""
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_("Seul un bon en brouillon peut être rechargé."))
        if not self.source_warehouse_id:
            raise UserError(_("Choisissez d'abord l'atelier émetteur."))
        loc = self.source_warehouse_id.lot_stock_id
        if not loc:
            raise UserError(_("Emplacement de stock de l'atelier introuvable."))
        allowed = self.company_id.producible_category_ids
        vals = []
        for product, qty in self.env['stock.quant']._read_group(
                [('location_id', '=', loc.id), ('quantity', '>', 0)],
                ['product_id'], ['quantity:sum']):
            if not product or qty <= 0:
                continue
            if allowed and product.categ_id not in allowed:
                continue
            vals.append((0, 0, {
                'product_id': product.id, 'quantity': qty, 'received_qty': 0.0}))
        if not vals:
            raise UserError(_(
                "Aucun produit en stock dans l'atelier « %s ».",
                self.source_warehouse_id.display_name))
        self.line_ids = [(5, 0, 0)] + vals
        self.message_post(body=_(
            "%(n)d produit(s) chargé(s) depuis le stock de l'atelier.",
            n=len(vals)))

    def action_view_picking(self):
        self.ensure_one()
        if not self.picking_id:
            return False
        return {
            'type': 'ir.actions.act_window', 'name': _("Transfert"),
            'res_model': 'stock.picking', 'res_id': self.picking_id.id,
            'view_mode': 'form', 'target': 'current',
        }

    # ----------------------------------------------------------- Activités
    def _notify_boutique(self):
        self.ensure_one()
        # Réceptionnaires désignés sur la boutique ; sinon tous les magasiniers.
        users = self.boutique_warehouse_id.boutique_receiver_ids
        if not users:
            group = self.env.ref('stock.group_stock_user', raise_if_not_found=False)
            users = group.user_ids if group else self.env['res.users']
        for user in users:
            self.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=BOUTIQUE_ACTIVITY,
                note=_("Le bon « %(n)s » attend la validation de réception "
                       "en boutique.", n=self.name))

    def _close_activities(self, feedback=None):
        for rec in self:
            acts = rec.activity_ids.filtered(lambda a: a.summary == BOUTIQUE_ACTIVITY)
            if acts:
                acts.sudo().action_feedback(
                    feedback=feedback or _("Réception traitée."))


class ProductionDeliveryLine(models.Model):
    _name = 'production.delivery.line'
    _description = "Ligne de bon de livraison production → boutique"

    delivery_id = fields.Many2one('production.delivery', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', string="Produit", required=True,
                                 domain="[('type', '=', 'consu')]")
    quantity = fields.Float(string="Quantité envoyée", default=1.0, required=True)
    available_qty = fields.Float(
        string="En stock (atelier)", compute='_compute_available_qty',
        help="Quantité produite / en stock de ce produit dans l'atelier "
             "émetteur.")
    received_qty = fields.Float(string="Quantité reçue", default=0.0,
                                help="Quantité réellement reçue par la boutique.")
    reception_diff = fields.Float(string="Écart", compute='_compute_reception_diff',
                                  store=True)
    product_uom_id = fields.Many2one('uom.uom', string="Unité",
                                     related='product_id.uom_id', readonly=True)
    sale_price = fields.Float(
        string="Prix de vente", digits='Product Price',
        compute='_compute_sale_price', store=True, readonly=False,
        precompute=True,
        help="Prix de vente unitaire, repris de la fiche produit au choix du "
             "produit et modifiable sur la ligne.")
    sale_value = fields.Float(
        string="Valeur envoyée", digits='Product Price',
        compute='_compute_sale_value', store=True,
        help="Quantité envoyée × prix de vente unitaire.")
    received_value = fields.Float(
        string="Valeur reçue", digits='Product Price',
        compute='_compute_sale_value', store=True,
        help="Quantité physiquement reçue × prix de vente unitaire.")
    company_id = fields.Many2one(related='delivery_id.company_id', store=True)

    @api.depends('product_id')
    def _compute_sale_price(self):
        for line in self:
            line.sale_price = line.product_id.lst_price

    @api.depends('quantity', 'received_qty', 'sale_price')
    def _compute_sale_value(self):
        for line in self:
            price = line.sale_price or 0.0
            line.sale_value = (line.quantity or 0.0) * price
            line.received_value = (line.received_qty or 0.0) * price

    @api.depends('quantity', 'received_qty')
    def _compute_reception_diff(self):
        for line in self:
            line.reception_diff = (line.received_qty or 0.0) - (line.quantity or 0.0)

    @api.depends('product_id', 'delivery_id.source_warehouse_id')
    def _compute_available_qty(self):
        for line in self:
            loc = line.delivery_id.source_warehouse_id.lot_stock_id
            if line.product_id and loc:
                quants = self.env['stock.quant'].search([
                    ('location_id', '=', loc.id),
                    ('product_id', '=', line.product_id.id)])
                line.available_qty = sum(quants.mapped('quantity'))
            else:
                line.available_qty = 0.0
