# -*- coding: utf-8 -*-
import base64
import io
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# Actions d'invendus qui SORTENT le produit (= colonne « Invendus »)
REMOVAL_ACTIONS = ('transform', 'donation', 'destroy')


class SopaiReconciliation(models.Model):
    _name = 'sopai.reconciliation'
    _description = "Rapprochement boutique"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default="/", copy=False, readonly=True, index=True)
    date = fields.Date(string="Date", default=fields.Date.context_today,
                       required=True, tracking=True)
    location_id = fields.Many2one(
        'stock.location', string="Emplacement boutique", required=True,
        default=lambda self: self._default_location(),
        domain="[('usage', '=', 'internal')]", tracking=True)
    state = fields.Selection([
        ('draft', "Brouillon"), ('validated', "Validé"), ('cancel', "Annulé")],
        default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('sopai.reconciliation.line', 'reconciliation_id',
                               string="Lignes", copy=False)
    generated_on = fields.Datetime(string="Généré le", readonly=True, copy=False)
    company_id = fields.Many2one('res.company', string="Société",
                                 default=lambda self: self.env.company, required=True)

    _sql_constraints = [
        ('unique_date_location', 'unique(date, location_id, company_id)',
         "Un rapprochement existe déjà pour cette date et cet emplacement."),
    ]

    def _default_location(self):
        wh = self.env.company.boutique_warehouse_id
        return wh.lot_stock_id.id if wh and wh.lot_stock_id else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'sopai.reconciliation') or '/'
        return super().create(vals_list)

    # --------------------------------------------------------- Génération
    def action_generate(self):
        self.ensure_one()
        if self.state not in ('draft',):
            raise UserError(_("Ce rapprochement n'est plus en brouillon."))
        if not self.location_id:
            raise UserError(_("Emplacement boutique manquant."))

        boutique_wh = self.company_id.boutique_warehouse_id
        if not boutique_wh:
            raise UserError(_("Configurez l'entrepôt boutique (Réglages > Inventaire)."))

        base = [('location_id', '=', self.location_id.id),
                ('state', '!=', 'cancel'), ('id', '!=', self.id)]
        prev_day = self.date - timedelta(days=1)
        prev = self.search(base + [('date', '=', prev_day)], limit=1)
        earlier = self.search(base + [('date', '<', self.date)], limit=1)
        if earlier and not prev:
            raise UserError(_(
                "Générez d'abord le rapprochement du %s (jour précédent).",
                prev_day.strftime('%d/%m/%Y')))

        treatments = self.env['sopai.invendus.treatment'].search([
            ('date', '=', self.date), ('location_id', '=', self.location_id.id),
            ('state', '=', 'confirmed')])
        if not treatments:
            raise UserError(_(
                "Validez d'abord « Traiter les invendus » du %s avant de "
                "générer le rapprochement.", self.date.strftime('%d/%m/%Y')))

        # Les retours d'invendus (don / transformation / destruction) doivent
        # avoir été TRAITÉS par les ateliers avant de rapprocher.
        pending = self.env['sopai.invendus.return'].search([
            ('treatment_id', 'in', treatments.ids),
            ('state', 'not in', ('treated', 'cancel'))])
        if pending:
            raise UserError(_(
                "Impossible de générer le rapprochement : les retours "
                "d'invendus suivants ne sont pas encore traités par les "
                "ateliers :\n%s",
                "\n".join("• %s (%s) — %s" % (
                    r.name, r.warehouse_id.display_name,
                    dict(r._fields['state'].selection).get(r.state))
                    for r in pending)))

        day_start = datetime.combine(self.date, time.min)
        day_end = datetime.combine(self.date, time.max)
        allowed = self.company_id.producible_category_ids

        # Reste à vendre de la veille (report)
        prev_reste = {}
        for line in prev.line_ids:
            prev_reste[line.product_id.id] = prev_reste.get(line.product_id.id, 0.0) \
                + line.remaining_qty

        # Reçu du jour (livraisons atelier -> boutique réceptionnées)
        received = {}
        deliveries = self.env['production.delivery'].search([
            ('state', '=', 'received'),
            ('boutique_warehouse_id', '=', boutique_wh.id),
            ('reception_date', '>=', day_start), ('reception_date', '<=', day_end)])
        for line in deliveries.line_ids:
            received[line.product_id.id] = received.get(line.product_id.id, 0.0) \
                + (line.received_qty or 0.0)

        # Vendu (POS)
        sold = {}
        configs = self.env['pos.config'].search([('warehouse_id', '=', boutique_wh.id)])
        if configs:
            for product, qty in self.env['pos.order.line']._read_group(
                    [('order_id.session_id.config_id', 'in', configs.ids),
                     ('order_id.date_order', '>=', day_start),
                     ('order_id.date_order', '<=', day_end),
                     ('order_id.state', 'in', ['paid', 'done', 'invoiced'])],
                    ['product_id'], ['qty:sum']):
                if product:
                    sold[product.id] = qty

        # Invendus ventilés par destination + Reste (remise en vente), lus
        # depuis le(s) traitement(s) confirmé(s) du jour.
        inv_by_action = {'transform': {}, 'donation': {}, 'destroy': {}}
        inv_resell = {}
        for line in treatments.mapped('line_ids'):
            if line.action in REMOVAL_ACTIONS:
                bucket = inv_by_action[line.action]
                bucket[line.product_id.id] = bucket.get(line.product_id.id, 0.0) \
                    + line.quantity
            elif line.action == 'resell':
                inv_resell[line.product_id.id] = inv_resell.get(line.product_id.id, 0.0) \
                    + line.quantity

        # On ne retient QUE les produits ayant réellement mouvementé dans la
        # journée : reçus (livraison du jour), vendus (POS) ou sortis en
        # invendu (don / transformation / destruction). Un produit qui n'a fait
        # que rester en stock (remise en vente sans vente ni livraison) n'est
        # pas repris. Le report veille (prev_reste) et les remises en vente
        # restent comptés dans la ligne des produits retenus.
        pids = set(received) | set(sold)
        for bucket in inv_by_action.values():
            pids |= set(bucket)
        self.line_ids.unlink()
        vals = []
        for pid in pids:
            product = self.env['product.product'].browse(pid)
            if allowed and product.categ_id not in allowed:
                continue
            vals.append((0, 0, {
                'product_id': pid,
                'received_qty': prev_reste.get(pid, 0.0) + received.get(pid, 0.0),
                'sale_price': product.lst_price,
                'sold_qty': sold.get(pid, 0.0),
                'transform_qty': inv_by_action['transform'].get(pid, 0.0),
                'donation_qty': inv_by_action['donation'].get(pid, 0.0),
                'destroy_qty': inv_by_action['destroy'].get(pid, 0.0),
                'remaining_qty': inv_resell.get(pid, 0.0),
            }))
        if not vals:
            raise UserError(_("Aucune donnée à rapprocher pour cette date."))
        self.write({'line_ids': vals, 'generated_on': fields.Datetime.now()})

    def action_validate(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("Seul un rapprochement en brouillon peut être validé."))
            if not rec.line_ids:
                raise UserError(_("Générez d'abord le rapprochement."))
            rec.state = 'validated'
            rec.message_post(body=_("Rapprochement validé par %(u)s.", u=self.env.user.name))

    def action_cancel(self):
        for rec in self:
            rec.state = 'cancel'

    def action_reset_draft(self):
        for rec in self:
            rec.state = 'draft'

    # --------------------------------------------------------- Export Excel
    def action_export_xlsx(self):
        self.ensure_one()
        try:
            import xlsxwriter
        except ImportError:
            raise UserError(_("La librairie xlsxwriter n'est pas disponible."))
        output = io.BytesIO()
        wb = xlsxwriter.Workbook(output, {'in_memory': True})
        ws = wb.add_worksheet("Rapprochement")
        head = wb.add_format({'bold': True, 'bg_color': '#DFE4EA', 'border': 1})
        cell = wb.add_format({'border': 1})
        num = wb.add_format({'border': 1, 'num_format': '#,##0.00'})
        headers = ["Produit", "Catégorie", "Reçu", "Vendu",
                   "Invendus théorique", "Invendu physique", "Écart",
                   "Valeur des invendus", "Dons", "Destruction",
                   "Transformation", "Remise en vente"]
        for col, title in enumerate(headers):
            ws.write(0, col, title, head)
        ws.set_column(0, 1, 28)
        ws.set_column(2, 11, 15)
        row = 1
        for line in self.line_ids:
            ws.write(row, 0, line.product_id.display_name or '', cell)
            ws.write(row, 1, line.category_id.display_name or '', cell)
            ws.write_number(row, 2, line.received_qty or 0.0, num)
            ws.write_number(row, 3, line.sold_qty or 0.0, num)
            ws.write_number(row, 4, line.theoretical_qty or 0.0, num)
            ws.write_number(row, 5, line.physique_qty or 0.0, num)
            ws.write_number(row, 6, line.ecart or 0.0, num)
            ws.write_number(row, 7, line.valeur_invendus or 0.0, num)
            ws.write_number(row, 8, line.donation_qty or 0.0, num)
            ws.write_number(row, 9, line.destroy_qty or 0.0, num)
            ws.write_number(row, 10, line.transform_qty or 0.0, num)
            ws.write_number(row, 11, line.remaining_qty or 0.0, num)
            row += 1
        wb.close()
        attachment = self.env['ir.attachment'].create({
            'name': "%s.xlsx" % (self.name or 'rapprochement'),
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


class SopaiReconciliationLine(models.Model):
    _name = 'sopai.reconciliation.line'
    _description = "Ligne de rapprochement"
    _order = 'product_id'

    reconciliation_id = fields.Many2one('sopai.reconciliation', required=True,
                                        ondelete='cascade')
    product_id = fields.Many2one('product.product', string="Produit", required=True)
    category_id = fields.Many2one('product.category', related='product_id.categ_id',
                                  string="Catégorie", store=True)
    received_qty = fields.Float(string="Reçu")
    sold_qty = fields.Float(string="Vendu")
    theoretical_qty = fields.Float(
        string="Invendus théorique", compute='_compute_amounts', store=True,
        help="Reçu − Vendu.")
    physique_qty = fields.Float(
        string="Invendu physique", compute='_compute_amounts', store=True,
        help="Total compté = dons + destruction + transformation + remise en "
             "vente.")
    ecart = fields.Float(
        string="Écart", compute='_compute_amounts', store=True,
        help="Invendus théorique − invendu physique (0 = cohérent).")
    sale_price = fields.Float(string="Prix de vente")
    valeur_invendus = fields.Float(
        string="Valeur des invendus", compute='_compute_amounts', store=True,
        help="Invendu physique × prix de vente.")
    # Traitements
    donation_qty = fields.Float(string="Dons")
    destroy_qty = fields.Float(string="Destruction")
    transform_qty = fields.Float(string="Transformation")
    remaining_qty = fields.Float(string="Remise en vente")
    company_id = fields.Many2one(related='reconciliation_id.company_id', store=True)

    @api.depends('received_qty', 'sold_qty', 'sale_price', 'donation_qty',
                 'transform_qty', 'destroy_qty', 'remaining_qty')
    def _compute_amounts(self):
        for line in self:
            line.theoretical_qty = line.received_qty - line.sold_qty
            line.physique_qty = (line.donation_qty + line.destroy_qty
                                 + line.transform_qty + line.remaining_qty)
            line.ecart = line.theoretical_qty - line.physique_qty
            line.valeur_invendus = line.physique_qty * line.sale_price
