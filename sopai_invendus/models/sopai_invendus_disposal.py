# -*- coding: utf-8 -*-
"""Opérations de destruction (rebut) et de don des invendus.

Le traitement d'un retour d'invendus déplace les produits « don » et
« destruction » vers des sous-emplacements d'attente (« Invendus à donner »,
« Invendus à détruire ») et crée une opération dédiée (brouillon). C'est à la
VALIDATION de cette opération — quand la destruction / le don est effectif —
que le stock sort définitivement et que l'écriture comptable est générée :
- Destruction : Dr 658200 | 658210 | 658220 (selon la cause) / Cr 361000
- Don         : Dr 658100 / Cr 361000
Valorisation au coût standard. Un smart button ouvre l'écriture générée.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .sopai_invendus_account import CAUSES, DESTINATION_LABELS

DESTROY_SUBLOC_NAME = "Invendus à détruire"
DONATION_SUBLOC_NAME = "Invendus à donner"


class SopaiInvendusDisposal(models.Model):
    _name = 'sopai.invendus.disposal'
    _description = "Destruction / Don d'invendus"
    _inherit = ['mail.thread', 'mail.activity.mixin',
                'sopai.invendus.account.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default="/", copy=False, readonly=True, index=True)
    disposal_type = fields.Selection([
        ('destroy', "Destruction"), ('donation', "Don")],
        string="Type", required=True, readonly=True)
    date = fields.Datetime(string="Date", default=lambda self: fields.Datetime.now(),
                           readonly=True)
    warehouse_id = fields.Many2one('stock.warehouse', string="Atelier",
                                   required=True, readonly=True)
    holding_location_id = fields.Many2one('stock.location', readonly=True)
    return_id = fields.Many2one('sopai.invendus.return', string="Retour d'origine",
                                readonly=True, ondelete='set null')
    invendus_id = fields.Many2one('sopai.invendus', string="Comptage d'origine",
                                  readonly=True, ondelete='set null')
    state = fields.Selection([
        ('draft', "À valider"), ('done', "Effectué"), ('cancel', "Annulé")],
        default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('sopai.invendus.disposal.line', 'disposal_id',
                               string="Produits", copy=False)
    account_move_id = fields.Many2one('account.move', string="Pièce comptable",
                                      readonly=True, copy=False)
    company_id = fields.Many2one('res.company', string="Société",
                                 default=lambda self: self.env.company, required=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                code = 'sopai.invendus.%s' % (vals.get('disposal_type') or 'destroy')
                vals['name'] = self.env['ir.sequence'].next_by_code(code) or '/'
        return super().create(vals_list)

    def _virtual_destination(self):
        self.ensure_one()
        xmlid = ('sopai_invendus.location_invendus_destroy'
                 if self.disposal_type == 'destroy'
                 else 'sopai_invendus.location_invendus_don')
        loc = self.env.ref(xmlid, raise_if_not_found=False)
        if not loc:
            raise UserError(_("Emplacement virtuel de sortie introuvable."))
        return loc

    def _destroy_debit_account(self, cause):
        company = self.company_id
        return {
            'casse': company.invendus_account_casse_id,
            'peremption': company.invendus_account_perime_id,
        }.get(cause) or company.invendus_account_destroy_id

    def action_validate(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("Cette opération n'est plus à valider."))
            if not rec.line_ids:
                raise UserError(_("Aucun produit à traiter."))
            if rec.disposal_type == 'destroy':
                # Destruction = opération de REBUT (stock.scrap) créée et
                # validée immédiatement, depuis le sous-emplacement d'attente.
                rec._do_scrap()
            else:
                # Don : transfert vers l'emplacement virtuel Don.
                picking_type = rec.warehouse_id.int_type_id
                dest = rec._virtual_destination()
                items = [(l.product_id, l.product_uom_id, l.quantity)
                         for l in rec.line_ids if l.quantity > 0]
                rec._invendus_make_picking(picking_type, rec.holding_location_id,
                                           dest, items, origin=rec.name)
            rec.write({'state': 'done'})
            rec.message_post(body=_("%(t)s validée par %(u)s.",
                                    t=DESTINATION_LABELS.get(rec.disposal_type),
                                    u=self.env.user.name))

    def action_generate_account_move(self):
        """Génère (manuellement) la pièce OD de la destruction / du don."""
        self.ensure_one()
        if self.state != 'done':
            raise UserError(_("Validez d'abord l'opération."))
        if self.account_move_id:
            raise UserError(_("L'écriture comptable a déjà été générée."))
        move = self._generate_od()
        if not move:
            raise UserError(_("Aucune écriture à générer."))
        self.account_move_id = move.id
        self.message_post(body=_("Écriture comptable générée par %(u)s.",
                                 u=self.env.user.name))

    def _do_scrap(self):
        """Crée et valide un Rebut (stock.scrap) par produit, depuis le
        sous-emplacement « Invendus à détruire »."""
        self.ensure_one()
        Scrap = self.env['stock.scrap']
        for line in self.line_ids:
            if line.quantity <= 0:
                continue
            scrap = Scrap.create({
                'product_id': line.product_id.id,
                'scrap_qty': line.quantity,
                'product_uom_id': line.product_uom_id.id,
                'location_id': self.holding_location_id.id,
                'company_id': self.company_id.id,
                'origin': self.name,
            })
            scrap.do_scrap()

    def _generate_od(self):
        self.ensure_one()
        company = self.company_id
        acc_stock = company.invendus_account_stock_id
        pos_label = self.return_id.boutique_location_id.display_name \
            if self.return_id else self.warehouse_id.display_name
        items = []
        for line in self.line_ids:
            if line.quantity <= 0:
                continue
            if self.disposal_type == 'destroy':
                debit = self._destroy_debit_account(line.cause)
            else:
                debit = company.invendus_account_donation_id
            items.append({
                'debit_account': debit, 'credit_account': acc_stock,
                'amount': self._invendus_std_value(
                    company, line.product_id, line.quantity),
                'label': _("%(t)s – %(p)s",
                           t=DESTINATION_LABELS.get(self.disposal_type),
                           p=line.product_id.display_name),
                'analytic': self._invendus_analytic_distribution(
                    destination=DESTINATION_LABELS.get(self.disposal_type),
                    pos=pos_label,
                    famille=line.product_id.categ_id.display_name,
                    cause=dict(CAUSES).get(line.cause)),
            })
        if not items:
            return self.env['account.move']
        return self._invendus_post_od(
            company, fields.Date.context_today(self),
            _("%(t)s invendus %(n)s",
              t=DESTINATION_LABELS.get(self.disposal_type), n=self.name),
            items, atelier=self.warehouse_id)

    def action_cancel(self):
        for rec in self:
            if rec.state == 'done':
                raise UserError(_("Une opération effectuée ne peut pas être "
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


class SopaiInvendusDisposalLine(models.Model):
    _name = 'sopai.invendus.disposal.line'
    _description = "Ligne de destruction / don d'invendus"

    disposal_id = fields.Many2one('sopai.invendus.disposal', required=True,
                                  ondelete='cascade')
    product_id = fields.Many2one('product.product', string="Produit", required=True)
    quantity = fields.Float(string="Quantité", required=True)
    cause = fields.Selection(CAUSES, string="Cause")
    product_uom_id = fields.Many2one('uom.uom', related='product_id.uom_id', readonly=True)
    company_id = fields.Many2one(related='disposal_id.company_id', store=True)
