# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

ATELIER_ACTIVITY = "Retour d'écart à confirmer"


class ProductionDeliveryReturn(models.Model):
    _name = 'production.delivery.return'
    _description = "Retour d'écart de réception (boutique → atelier)"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default="/", copy=False, readonly=True, index=True)
    date = fields.Datetime(string="Date", default=lambda self: fields.Datetime.now(),
                           readonly=True)
    delivery_id = fields.Many2one('production.delivery', string="Livraison d'origine",
                                  readonly=True, ondelete='cascade')
    source_warehouse_id = fields.Many2one('stock.warehouse', string="Atelier",
                                          required=True, readonly=True)
    boutique_warehouse_id = fields.Many2one('stock.warehouse', string="Boutique",
                                            required=True, readonly=True)
    state = fields.Selection([
        ('to_confirm', "À confirmer (atelier)"),
        ('confirmed', "Confirmé"), ('cancel', "Annulé")],
        default='to_confirm', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('production.delivery.return.line', 'return_id',
                               string="Écarts", copy=False)
    confirmed_by_id = fields.Many2one('res.users', string="Confirmé par",
                                      readonly=True, copy=False)
    confirm_date = fields.Datetime(string="Date de confirmation", readonly=True, copy=False)
    company_id = fields.Many2one('res.company', string="Société",
                                 default=lambda self: self.env.company, required=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'production.delivery.return') or '/'
        return super().create(vals_list)

    def action_confirm(self):
        """L'atelier confirme l'écart constaté au comptage de la boutique. Un
        manque est déjà resté dans le stock de l'atelier (non parti à la
        boutique) ; un surplus a été sorti en plus. La confirmation clôture la
        traçabilité côté pâtisserie / boulangerie."""
        for rec in self:
            if rec.state != 'to_confirm':
                raise UserError(_("Ce retour n'est plus à confirmer."))
            rec.source_warehouse_id._assert_user_allowed('sender')
            rec.write({
                'state': 'confirmed', 'confirmed_by_id': self.env.user.id,
                'confirm_date': fields.Datetime.now(),
            })
            rec._close_activities(feedback=_("Écart confirmé par l'atelier."))
            rec.message_post(body=_("Retour d'écart CONFIRMÉ par %(u)s.",
                                    u=self.env.user.name))

    def action_cancel(self):
        for rec in self:
            if rec.state == 'confirmed':
                raise UserError(_("Un retour confirmé ne peut pas être annulé."))
            rec.write({'state': 'cancel'})
            rec._close_activities(feedback=_("Retour annulé."))

    def _notify_atelier(self):
        """Programme une activité à l'expéditeur de la livraison (l'atelier)."""
        for rec in self:
            user = rec.delivery_id.sent_by_id
            if not user:
                continue
            rec.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=ATELIER_ACTIVITY,
                note=_("La boutique a reçu une partie de « %(n)s ». "
                       "Confirmez le retour de l'écart.", n=rec.delivery_id.name))

    def _close_activities(self, feedback=None):
        for rec in self:
            acts = rec.activity_ids.filtered(lambda a: a.summary == ATELIER_ACTIVITY)
            if acts:
                acts.sudo().action_feedback(feedback=feedback or _("Traité."))


class ProductionDeliveryReturnLine(models.Model):
    _name = 'production.delivery.return.line'
    _description = "Ligne de retour d'écart de réception"

    return_id = fields.Many2one('production.delivery.return', required=True,
                                ondelete='cascade')
    product_id = fields.Many2one('product.product', string="Produit", required=True)
    quantity_sent = fields.Float(string="Envoyée", readonly=True)
    quantity_received = fields.Float(string="Reçue", readonly=True)
    quantity = fields.Float(
        string="Écart (retour)", required=True,
        help="Écart entre l'envoi de l'atelier et le comptage physique de la "
             "boutique. Positif = manque (quantité restée au stock de "
             "l'atelier) ; négatif = surplus (la boutique a compté plus que "
             "l'atelier n'a déclaré envoyer).")
    product_uom_id = fields.Many2one('uom.uom', related='product_id.uom_id', readonly=True)
    company_id = fields.Many2one(related='return_id.company_id', store=True)
