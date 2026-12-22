# -*- coding: utf-8 -*-
from datetime import datetime, time

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

MAGASINIER_GROUP = 'product_stock_request.group_stock_request_magasinier'
VERIFY_ACTIVITY_SUMMARY = "Demande de stock a verifier"
# Type de notification temps réel (bus) écouté par le JS du magasinier
BUS_NOTIF = 'product_stock_request.new_request'


class StockRequest(models.Model):
    _name = 'stock.request'
    _description = "Demande de stock"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc, id desc'

    name = fields.Char(string="Reference", required=True, copy=False,
                       readonly=True, default='/', index=True)
    requester_id = fields.Many2one('res.users', string="Demandeur",
        required=True, tracking=True, default=lambda self: self.env.user)
    request_date = fields.Datetime(string="Date de la demande",
        default=fields.Datetime.now, tracking=True)
    destination_partner_id = fields.Many2one('res.partner',
        string="Destination", required=True, tracking=True,
        domain="[('is_delivery_destination', '=', True)]",
        default=lambda self: self.env.user.sudo().stock_destination_id.id or False)
    warehouse_id = fields.Many2one('stock.warehouse', string="Entrepot",
        required=True,
        default=lambda self: self._default_warehouse())
    state = fields.Selection([
        ('draft', "Brouillon"), ('submitted', "Soumise"),
        ('verified', "Verifiee"), ('done', "Livree"), ('cancel', "Annulee"),
    ], string="Etat", default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('stock.request.line', 'request_id',
        string="Produits demandes", copy=True)
    picking_id = fields.Many2one('stock.picking', string="Livraison",
        readonly=True, copy=False)
    picking_count = fields.Integer(compute='_compute_picking_count')
    delivery_state = fields.Selection(related='picking_id.state',
        string="Etat de la livraison")
    verified_by_id = fields.Many2one('res.users', string="Verifiee par",
        readonly=True, copy=False)
    verified_date = fields.Datetime(string="Date de verification",
        readonly=True, copy=False)
    note = fields.Text(string="Remarques")
    usage_purpose = fields.Text(string="Usage prevu",
        help="Decrit l'usage qui sera fait des produits demandes.")
    request_type = fields.Selection([
        ('recurrent', "Régulière"), ('exceptional', "Exceptionnelle")],
        string="Type de demande", default='recurrent', required=True, tracking=True)
    sale_order_id = fields.Many2one('sale.order',
        string="Commande client (justificatif)", copy=False, tracking=True,
        domain="[('state', '=', 'sale')]",
        help="Obligatoire pour une demande EXCEPTIONNELLE : commande client "
             "qui justifie le dépassement de la limite journalière.")
    is_initiated_by_management = fields.Boolean(
        string="Initie par la gerance", tracking=True)
    company_id = fields.Many2one('res.company', string="Societe",
        required=True, default=lambda self: self.env.company)

    # Réception côté demandeur (après livraison)
    reception_state = fields.Selection([
        ('pending', "En attente"),
        ('received', "Reçue"),
        ('refused', "Refusée"),
    ], string="Réception", default='pending', tracking=True, copy=False)
    reception_date = fields.Datetime(string="Date de réception",
        readonly=True, copy=False)
    received_by_id = fields.Many2one('res.users', string="Réception par",
        readonly=True, copy=False)
    refusal_reason = fields.Text(string="Motif du refus",
        readonly=True, copy=False)

    @api.depends('picking_id')
    def _compute_picking_count(self):
        for req in self:
            req.picking_count = 1 if req.picking_id else 0

    @api.model
    def _default_warehouse(self):
        company = self.env.company
        return company.stock_request_default_warehouse_id.id \
            or self.env['stock.warehouse'].search(
                [('company_id', '=', company.id)], limit=1).id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('stock.request') or '/'
        return super().create(vals_list)

    def _check_products_requestable(self):
        self.ensure_one()
        blocked = self.line_ids.filtered(
            lambda l: l.product_id and not l.product_id.stock_request_allowed)
        if blocked:
            raise UserError(_(
                "Ces produits ne sont pas demandables (leur catégorie n'est "
                "pas cochée « Demandable en demande de stock ») :\n\n%(p)s",
                p="\n".join("- %s" % l.product_id.display_name
                            for l in blocked)))

    def _check_magasinier(self):
        if not self.env.user.has_group(MAGASINIER_GROUP):
            raise UserError(_("Action reservee au Magasinier."))

    def _check_stock_availability(self):
        self.ensure_one()
        insuf = []
        for line in self.line_ids:
            rounding = line.product_uom_id.rounding or 0.01
            if float_compare(line.quantity, line.available_qty,
                             precision_rounding=rounding) > 0:
                insuf.append(_("- %(p)s : demande %(q).2f, disponible %(a).2f",
                               p=line.product_id.display_name,
                               q=line.quantity, a=line.available_qty))
        if insuf:
            raise UserError(_(
                "Stock insuffisant.\n\n%(d)s\n\nReduisez les quantites "
                "ou attendez le reapprovisionnement.",
                d="\n".join(insuf)))

    def _notify_magasiniers(self):
        self.ensure_one()
        group = self.env.ref(MAGASINIER_GROUP, raise_if_not_found=False)
        if not group:
            return
        for user in group.user_ids:
            self.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=VERIFY_ACTIVITY_SUMMARY,
                note=_("La demande de stock « %(n)s » attend votre verification.",
                       n=self.name))

    def _notify_magasiniers_sound(self, message=None):
        """Notification temps réel (bus) → bip sonore chez les magasiniers
        dont l'Odoo est ouvert (tablette)."""
        self.ensure_one()
        group = self.env.ref(MAGASINIER_GROUP, raise_if_not_found=False)
        if not group:
            return
        payload = {
            'message': message or _(
                "Nouvelle demande de stock « %(n)s » à vérifier.", n=self.name),
            'request_id': self.id,
        }
        bus = self.env['bus.bus']
        for user in group.user_ids:
            bus._sendone(user.partner_id, BUS_NOTIF, payload)

    def _check_can_receive(self):
        self.ensure_one()
        if self.env.user == self.requester_id \
                or self.env.user.has_group('base.group_system'):
            return
        raise UserError(_(
            "Seul le demandeur peut valider ou refuser la réception."))

    def _notify_magasiniers_refusal(self, reason):
        self.ensure_one()
        group = self.env.ref(MAGASINIER_GROUP, raise_if_not_found=False)
        if not group:
            return
        for user in group.user_ids:
            self.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=_("Réception refusée : %s", self.name),
                note=_("La réception de la demande « %(n)s » a été REFUSÉE.\n"
                       "Motif : %(r)s", n=self.name, r=reason))
        self._notify_magasiniers_sound(
            message=_("Réception REFUSÉE pour « %(n)s ».", n=self.name))

    def _close_activities(self, feedback=None):
        for req in self:
            activities = req.activity_ids.filtered(
                lambda a: a.summary == VERIFY_ACTIVITY_SUMMARY)
            if activities:
                activities.sudo().action_feedback(
                    feedback=feedback or _("Demande de stock traitee."))

    def _create_delivery(self):
        self.ensure_one()
        warehouse = self.warehouse_id
        picking_type = warehouse.out_type_id
        if not picking_type:
            raise UserError(_("Aucun type d'operation de livraison configure."))
        location_id = picking_type.default_location_src_id or warehouse.lot_stock_id
        location_dest_id = picking_type.default_location_dest_id \
            or self.env['stock.location'].search([('usage', '=', 'customer')], limit=1)
        if not location_id or not location_dest_id:
            raise UserError(_("Emplacements source/destination introuvables."))
        move_vals = []
        now = fields.Datetime.now()
        for line in self.line_ids:
            move_vals.append((0, 0, {
                'product_id': line.product_id.id,
                'product_uom_qty': line.quantity,
                'product_uom': line.product_uom_id.id,
                'location_id': location_id.id,
                'location_dest_id': location_dest_id.id,
                'company_id': self.company_id.id,
                'date': now,
            }))
        picking = self.env['stock.picking'].create({
            'picking_type_id': picking_type.id,
            'partner_id': self.destination_partner_id.id,
            'location_id': location_id.id,
            'location_dest_id': location_dest_id.id,
            'scheduled_date': fields.Datetime.now(),
            'origin': self.name,
            'company_id': self.company_id.id,
            'move_ids': move_vals,
            'stock_request_id': self.id,
        })
        picking.action_confirm()
        return picking

    def _check_request_type_rules(self):
        """Régulière : contrôle de la limite journalière par destination.
        Exceptionnelle : bon de commande justificatif obligatoire."""
        self.ensure_one()
        if self.request_type == 'exceptional':
            if not self.sale_order_id:
                raise UserError(_(
                    "Demande EXCEPTIONNELLE : sélectionnez la commande client "
                    "justificative."))
            return
        self._check_daily_limits()

    def _check_daily_limits(self):
        """Vérifie que, pour la destination et le jour de la demande, la
        quantité demandée par produit (toutes demandes régulières du jour
        confondues) ne dépasse pas la limite définie sur le produit."""
        self.ensure_one()
        req_dt = self.request_date or fields.Datetime.now()
        day = req_dt.date()
        day_start = datetime.combine(day, time.min)
        day_end = datetime.combine(day, time.max)
        Line = self.env['stock.request.line']

        # Quantité voulue par produit dans CETTE demande
        wanted = {}
        for line in self.line_ids:
            wanted[line.product_id] = wanted.get(line.product_id, 0.0) \
                + line.quantity

        errors = []
        for product, qty in wanted.items():
            limit = product.stock_request_daily_limit
            if not limit:
                continue  # 0 = pas de limite
            already = sum(Line.search([
                ('product_id', '=', product.id),
                ('request_id', '!=', self.id),
                ('request_id.destination_partner_id', '=',
                 self.destination_partner_id.id),
                ('request_id.request_type', '=', 'recurrent'),
                ('request_id.state', '!=', 'cancel'),
                ('request_id.request_date', '>=', day_start),
                ('request_id.request_date', '<=', day_end),
            ]).mapped('quantity'))
            if float_compare(already + qty, limit,
                             precision_rounding=product.uom_id.rounding or 0.01) > 0:
                errors.append(_(
                    "- %(p)s : %(tot).2f pour aujourd'hui (déjà %(a).2f "
                    "+ %(q).2f), limite %(l).2f.",
                    p=product.display_name, tot=already + qty,
                    a=already, q=qty, l=limit))
        if errors:
            raise UserError(_(
                "Limite journalière dépassée pour la destination « %(d)s » "
                "(demande RÉGULIÈRE) :\n\n%(e)s\n\n"
                "Passez la demande en « Exceptionnelle » et joignez le bon "
                "de commande justificatif.",
                d=self.destination_partner_id.display_name,
                e="\n".join(errors)))

    def _add_auto_followers(self):
        """Ajoute les abonnés configurés (Réglages > Inventaire) comme
        followers de la demande, pour qu'ils reçoivent les notifications."""
        for req in self:
            partners = req.company_id.stock_request_follower_ids
            if partners:
                req.message_subscribe(partner_ids=partners.ids)

    def action_submit(self):
        for req in self:
            if req.state != 'draft':
                raise UserError(_("Seule une demande en brouillon peut etre soumise."))
            if not req.line_ids:
                raise UserError(_("Ajoutez au moins un produit."))
            req._check_products_requestable()
            req._check_stock_availability()
            req._check_request_type_rules()
            req.state = 'submitted'
            req._notify_magasiniers()
            req._notify_magasiniers_sound()
            req._add_auto_followers()
            req.message_post(body=_("Demande soumise au magasinier par %(u)s.", u=self.env.user.name))

    def action_verify(self):
        self._check_magasinier()
        for req in self:
            if req.state != 'submitted':
                raise UserError(_("Seule une demande soumise peut etre verifiee."))
            if not req.line_ids:
                raise UserError(_("La demande ne contient aucun produit."))
            req._check_stock_availability()
            picking = req._create_delivery()
            req.write({
                'state': 'verified', 'picking_id': picking.id,
                'verified_by_id': self.env.user.id,
                'verified_date': fields.Datetime.now(),
            })
            req._close_activities()
            req._add_auto_followers()
            req.message_post(body=_("Demande verifiee par %(u)s. Livraison %(p)s creee.",
                                    u=self.env.user.name, p=picking.name))

    def action_cancel(self):
        for req in self:
            if req.state == 'cancel':
                continue
            if req.picking_id and req.picking_id.state == 'done':
                # Demande deja livree : retour des produits livres vers
                # l'entrepot source (contre-mouvement, negatif force).
                req.picking_id.stock_request_reverse_forced(origin=req.name)
                req.message_post(body=_(
                    "Demande annulee par %(u)s — produits livres repris "
                    "(retour vers l'entrepot).", u=self.env.user.name))
            elif req.picking_id and req.picking_id.state not in ('done', 'cancel'):
                req.picking_id.action_cancel()
            req.state = 'cancel'
            req._close_activities(feedback=_("Demande annulee."))
            req.message_post(body=_("Demande annulee."))

    def action_reset_draft(self):
        for req in self:
            if req.state == 'done':
                raise UserError(_("Une demande livree ne peut pas revenir en brouillon."))
            req.state = 'draft'

    def action_confirm_reception(self):
        for req in self:
            req._check_can_receive()
            if req.state != 'done':
                raise UserError(_(
                    "La réception ne peut être validée qu'après la livraison."))
            if req.reception_state != 'pending':
                raise UserError(_("La réception a déjà été traitée."))
            req.write({
                'reception_state': 'received',
                'reception_date': fields.Datetime.now(),
                'received_by_id': self.env.user.id,
            })
            req._add_auto_followers()
            req.message_post(body=_(
                "Réception VALIDÉE par %(u)s.", u=self.env.user.name))

    def action_refuse_reception(self):
        self.ensure_one()
        self._check_can_receive()
        if self.state != 'done':
            raise UserError(_(
                "La réception ne peut être refusée qu'après la livraison."))
        if self.reception_state != 'pending':
            raise UserError(_("La réception a déjà été traitée."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Refuser la réception"),
            'res_model': 'stock.request.refuse.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_request_id': self.id},
        }

    def _do_refuse_reception(self, reason):
        self.ensure_one()
        self._check_can_receive()
        if self.state != 'done' or self.reception_state != 'pending':
            raise UserError(_("La réception a déjà été traitée."))
        self.write({
            'reception_state': 'refused',
            'reception_date': fields.Datetime.now(),
            'received_by_id': self.env.user.id,
            'refusal_reason': reason,
        })
        self._notify_magasiniers_refusal(reason)
        self._add_auto_followers()
        self.message_post(body=_(
            "Réception REFUSÉE par %(u)s. Motif : %(r)s",
            u=self.env.user.name, r=reason))

    def action_view_picking(self):
        self.ensure_one()
        if not self.picking_id:
            return False
        return {
            'type': 'ir.actions.act_window', 'name': _("Livraison"),
            'res_model': 'stock.picking', 'res_id': self.picking_id.id,
            'view_mode': 'form', 'target': 'current',
        }
