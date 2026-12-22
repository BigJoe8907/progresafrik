# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .sopai_invendus_account import CAUSES
from .sopai_invendus_disposal import DESTROY_SUBLOC_NAME, DONATION_SUBLOC_NAME

RETURN_ACTIONS = [
    ('transform', "Transformation"),
    ('donation', "Don"),
    ('destroy', "Destruction"),
]

# Sous-emplacement de l'atelier où attendent les invendus à transformer
# (stock interne : la fiche de production les consommera).
TRANSFO_SUBLOC_NAME = "Invendus à transformer"


class SopaiInvendusReturn(models.Model):
    _name = 'sopai.invendus.return'
    _description = "Retour d'invendus vers l'atelier"
    _inherit = ['mail.thread', 'mail.activity.mixin',
                'sopai.invendus.account.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default="/", copy=False, readonly=True, index=True)
    date = fields.Datetime(string="Date", default=lambda self: fields.Datetime.now(),
                           readonly=True)
    invendus_id = fields.Many2one('sopai.invendus', string="Comptage d'origine",
                                  readonly=True, ondelete='set null')
    treatment_id = fields.Many2one('sopai.invendus.treatment',
                                   string="Traitement d'origine",
                                   readonly=True, ondelete='set null')
    warehouse_id = fields.Many2one('stock.warehouse', string="Atelier",
                                   required=True, readonly=True)
    boutique_location_id = fields.Many2one('stock.location', string="Boutique",
                                           required=True, readonly=True)
    state = fields.Selection([
        ('to_validate', "À valider (direction)"),
        ('sent', "À réceptionner"), ('received', "Reçu"),
        ('treated', "Traité"), ('cancel', "Annulé")],
        default='to_validate', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('sopai.invendus.return.line', 'return_id',
                               string="Produits", copy=False)
    reception_picking_id = fields.Many2one('stock.picking', readonly=True, copy=False)
    account_move_id = fields.Many2one(
        'account.move', string="Pièce comptable", readonly=True, copy=False,
        help="Pièce OD générée au traitement (reclassement transformation, "
             "charges de don / destruction).")
    company_id = fields.Many2one('res.company', string="Société",
                                 default=lambda self: self.env.company, required=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'sopai.invendus.return') or '/'
        return super().create(vals_list)

    def _destination_location(self, action):
        # Les produits RESTENT en stock atelier, dans un sous-emplacement
        # d'attente selon l'action : transformation -> « à transformer »
        # (consommé en production), don -> « à donner », destruction ->
        # « à détruire ». La sortie définitive (et l'écriture) se fait plus
        # tard : consommation en production, ou validation de l'opération
        # Don / Destruction dédiée.
        name = {
            'transform': TRANSFO_SUBLOC_NAME,
            'donation': DONATION_SUBLOC_NAME,
            'destroy': DESTROY_SUBLOC_NAME,
        }.get(action)
        if not name:
            return False
        return self._invendus_get_subloc(self.warehouse_id.lot_stock_id, name)

    def _make_picking(self, src, dest, items):
        """items : liste de (product, uom, qty). Crée et valide un transfert."""
        picking_type = self.warehouse_id.int_type_id
        if not picking_type:
            raise UserError(_("Type de transfert interne introuvable pour l'atelier."))
        now = fields.Datetime.now()
        moves = [(0, 0, {
            'product_id': product.id, 'product_uom_qty': qty,
            'product_uom': uom.id, 'location_id': src.id,
            'location_dest_id': dest.id, 'company_id': self.company_id.id,
            'date': now,
        }) for product, uom, qty in items if qty > 0]
        if not moves:
            return False
        picking = self.env['stock.picking'].create({
            'picking_type_id': picking_type.id,
            'location_id': src.id, 'location_dest_id': dest.id,
            'origin': self.name, 'company_id': self.company_id.id,
            'move_ids': moves,
        })
        picking.action_confirm()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking.with_context(skip_backorder=True, cancel_backorder=True)._action_done()
        return picking

    def action_validate_direction(self):
        """Décision de la direction : les actions retenues (éventuellement
        modifiées ligne par ligne) sont figées et le retour part à l'atelier."""
        for rec in self:
            if rec.state != 'to_validate':
                raise UserError(_("Ce retour n'est plus à valider par la direction."))
            if not rec.line_ids:
                raise UserError(_("Aucun produit à retourner."))
            rec.write({'state': 'sent'})
            rec.message_post(body=_(
                "Traitement validé par la direction (%(u)s) ; envoyé à l'atelier.",
                u=self.env.user.name))

    def action_confirm_reception(self):
        for rec in self:
            if rec.state != 'sent':
                raise UserError(_("Seul un retour à réceptionner peut être reçu."))
            dest = rec.warehouse_id.lot_stock_id
            items = [(l.product_id, l.product_uom_id, l.quantity) for l in rec.line_ids]
            picking = rec._make_picking(rec.boutique_location_id, dest, items)
            rec.write({'state': 'received', 'reception_picking_id': picking.id if picking else False})
            rec.message_post(body=_("Retour réceptionné par %(u)s.", u=self.env.user.name))

    def action_treat(self):
        for rec in self:
            if rec.state != 'received':
                raise UserError(_("Réceptionnez d'abord le retour."))
            src = rec.warehouse_id.lot_stock_id
            by_dest = {}
            for line in rec.line_ids:
                dest = rec._destination_location(line.action)
                if dest and line.quantity > 0:
                    by_dest.setdefault(dest, []).append(
                        (line.product_id, line.product_uom_id, line.quantity))
            for dest, items in by_dest.items():
                rec._make_picking(src, dest, items)
            # AUCUNE écriture au traitement du retour : les produits attendent
            # dans les sous-emplacements (à transformer / à donner / à
            # détruire). Les écritures sont générées uniquement à la validation
            # des rubriques Transformation / Don / Destruction.
            rec._create_disposals()
            rec.write({'state': 'treated'})
            rec.message_post(body=_(
                "Retour traité par %(u)s : produits placés en attente de "
                "transformation / don / destruction.", u=self.env.user.name))

    def _create_disposals(self):
        """Crée les opérations Destruction / Don (brouillon) à partir des
        lignes concernées ; elles seront validées dans leur menu dédié."""
        self.ensure_one()
        mapping = {'destroy': DESTROY_SUBLOC_NAME, 'donation': DONATION_SUBLOC_NAME}
        Disposal = self.env['sopai.invendus.disposal']
        for dtype, subloc_name in mapping.items():
            dlines = self.line_ids.filtered(
                lambda l: l.action == dtype and l.quantity > 0)
            if not dlines:
                continue
            holding = self._invendus_get_subloc(
                self.warehouse_id.lot_stock_id, subloc_name)
            Disposal.create({
                'disposal_type': dtype,
                'warehouse_id': self.warehouse_id.id,
                'holding_location_id': holding.id,
                'return_id': self.id, 'invendus_id': self.invendus_id.id,
                'line_ids': [(0, 0, {
                    'product_id': l.product_id.id, 'quantity': l.quantity,
                    'cause': l.cause}) for l in dlines],
            })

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
            if rec.state == 'treated':
                raise UserError(_("Un retour traité ne peut pas être annulé."))
            rec.state = 'cancel'


class SopaiInvendusReturnLine(models.Model):
    _name = 'sopai.invendus.return.line'
    _description = "Ligne de retour d'invendus"

    return_id = fields.Many2one('sopai.invendus.return', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', string="Produit", required=True)
    quantity = fields.Float(string="Quantité", required=True)
    action = fields.Selection(RETURN_ACTIONS, string="Traitement", required=True)
    cause = fields.Selection(CAUSES, string="Cause")
    product_uom_id = fields.Many2one('uom.uom', related='product_id.uom_id', readonly=True)
    company_id = fields.Many2one(related='return_id.company_id', store=True)
