# -*- coding: utf-8 -*-
import base64
import io
from datetime import datetime, time

import xlsxwriter

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class StockAtDateReportWizard(models.TransientModel):
    _name = 'stock.at.date.report.wizard'
    _description = "Rapport : état de stock à une date"

    report_date = fields.Date(
        string="Date d'arrêté", required=True, default=fields.Date.context_today,
        help="Le rapport affiche le stock TEL QU'IL ÉTAIT à cette date "
             "(mouvements validés jusqu'à cette date, antidatages compris).",
    )
    company_id = fields.Many2one(
        'res.company', string="Société", required=True,
        default=lambda self: self.env.company,
    )
    warehouse_id = fields.Many2one('stock.warehouse', string="Entrepôt")
    location_id = fields.Many2one(
        'stock.location', string="Emplacement",
        domain="[('usage', '=', 'internal')]",
        help="Limiter à un emplacement (et ses sous-emplacements). "
             "Sinon, tous les emplacements internes.",
    )
    category_id = fields.Many2one('product.category', string="Catégorie de produit")
    product_ids = fields.Many2many('product.product', string="Produits")
    hide_zero_qty = fields.Boolean(string="Masquer les quantités nulles", default=True)

    line_ids = fields.One2many(
        'stock.at.date.report.line', 'wizard_id', string="Résultats")
    line_count = fields.Integer(string="Nb de lignes", compute='_compute_totals')
    total_quantity = fields.Float(
        string="Quantité totale", compute='_compute_totals',
        digits='Product Unit of Measure')

    xlsx_file = fields.Binary(string="Fichier Excel", readonly=True)
    xlsx_filename = fields.Char(string="Nom du fichier")

    @api.depends('line_ids', 'line_ids.quantity')
    def _compute_totals(self):
        for wizard in self:
            wizard.line_count = len(wizard.line_ids)
            wizard.total_quantity = sum(wizard.line_ids.mapped('quantity'))

    def _get_scope_locations(self):
        """Emplacements internes concernés par le rapport."""
        Location = self.env['stock.location']
        if self.location_id:
            return Location.search([
                ('id', 'child_of', self.location_id.id), ('usage', '=', 'internal')])
        if self.warehouse_id:
            return Location.search([
                ('id', 'child_of', self.warehouse_id.view_location_id.id),
                ('usage', '=', 'internal')])
        return Location.search([
            ('usage', '=', 'internal'),
            ('company_id', 'in', [False, self.company_id.id]),
        ])

    def _generate_lines(self):
        """Calcule le stock (quantités) à la date d'arrêté par (produit, emplacement),
        via l'agrégation des mouvements validés IN - OUT jusqu'à la date."""
        self.ensure_one()
        if not self.report_date:
            raise UserError(_("Veuillez saisir une date d'arrêté."))

        at = datetime.combine(self.report_date, time.max)
        locations = self._get_scope_locations()
        if not locations:
            raise UserError(_("Aucun emplacement interne trouvé pour ce périmètre."))
        loc_ids = locations.ids

        Move = self.env['stock.move']
        base = [('state', '=', 'done'), ('date', '<=', at),
                ('company_id', '=', self.company_id.id)]
        product_domain = []
        if self.product_ids:
            product_domain.append(('product_id', 'in', self.product_ids.ids))
        if self.category_id:
            product_domain.append(('product_id.categ_id', 'child_of', self.category_id.id))

        in_domain = base + [('location_dest_id', 'in', loc_ids)] + product_domain
        out_domain = base + [('location_id', 'in', loc_ids)] + product_domain

        qty_by_key = {}
        for product, location, qty in Move._read_group(
                in_domain, ['product_id', 'location_dest_id'], ['product_qty:sum']):
            key = (product.id, location.id)
            qty_by_key[key] = qty_by_key.get(key, 0.0) + qty
        for product, location, qty in Move._read_group(
                out_domain, ['product_id', 'location_id'], ['product_qty:sum']):
            key = (product.id, location.id)
            qty_by_key[key] = qty_by_key.get(key, 0.0) - qty

        self.line_ids.unlink()
        Product = self.env['product.product']
        precision = self.env['decimal.precision'].precision_get('Product Unit of Measure')
        vals_list = []
        for (product_id, location_id), qty in qty_by_key.items():
            if self.hide_zero_qty and abs(qty) < 10 ** (-precision):
                continue
            product = Product.browse(product_id)
            vals_list.append({
                'wizard_id': self.id,
                'product_id': product_id,
                'location_id': location_id,
                'uom_id': product.uom_id.id,
                'quantity': qty,
            })
        self.env['stock.at.date.report.line'].create(vals_list)

    def action_view(self):
        self._generate_lines()
        return {
            'type': 'ir.actions.act_window',
            'name': _("État de stock au %s") % self.report_date.strftime('%d/%m/%Y'),
            'res_model': 'stock.at.date.report.line',
            'view_mode': 'list',
            'domain': [('wizard_id', '=', self.id)],
            'target': 'current',
        }

    def action_print(self):
        self._generate_lines()
        return self.env.ref(
            'stock_backdate_alerts.action_report_stock_at_date').report_action(self)

    def action_export_xlsx(self):
        """Génère un fichier Excel mis en forme (mêmes données que le rapport)
        et le retourne en téléchargement direct."""
        self._generate_lines()
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = book.add_worksheet(_("État de stock"))

        accent = '#15495F'
        f_title = book.add_format({'bold': True, 'font_size': 15, 'font_color': '#17242C'})
        f_meta = book.add_format({'font_size': 10, 'font_color': '#5C6D77'})
        f_head = book.add_format({
            'bold': True, 'font_color': '#FFFFFF', 'bg_color': accent,
            'align': 'left', 'valign': 'vcenter', 'border': 1, 'border_color': accent,
        })
        f_head_num = book.add_format({
            'bold': True, 'font_color': '#FFFFFF', 'bg_color': accent,
            'align': 'right', 'valign': 'vcenter', 'border': 1, 'border_color': accent,
        })
        f_txt = book.add_format({'border': 1, 'border_color': '#DBE2E6'})
        f_muted = book.add_format({'border': 1, 'border_color': '#DBE2E6', 'font_color': '#5C6D77'})
        f_qty = book.add_format({'border': 1, 'border_color': '#DBE2E6', 'num_format': '#,##0.00', 'align': 'right'})
        f_tot_lbl = book.add_format({'bold': True, 'top': 2, 'top_color': accent})
        f_tot_qty = book.add_format({'bold': True, 'top': 2, 'top_color': accent, 'num_format': '#,##0.00', 'align': 'right'})

        sheet.set_column(0, 0, 16)
        sheet.set_column(1, 1, 40)
        sheet.set_column(2, 2, 26)
        sheet.set_column(3, 3, 16)
        sheet.set_column(4, 4, 12)

        sheet.write(0, 0, _("État de stock à une date"), f_title)
        meta = _("Date d'arrêté : %s") % self.report_date.strftime('%d/%m/%Y')
        meta += _("   |   Société : %s") % (self.company_id.name or '')
        if self.warehouse_id:
            meta += _("   |   Entrepôt : %s") % self.warehouse_id.name
        if self.location_id:
            meta += _("   |   Emplacement : %s") % self.location_id.display_name
        if self.category_id:
            meta += _("   |   Catégorie : %s") % self.category_id.display_name
        sheet.write(1, 0, meta, f_meta)

        header_row = 3
        headers = [_("Réf."), _("Produit"), _("Entrepôt"), _("Quantité"), _("UdM")]
        for col, label in enumerate(headers):
            sheet.write(header_row, col, label, f_head_num if col == 3 else f_head)
        sheet.freeze_panes(header_row + 1, 0)

        row = header_row + 1
        for line in self.line_ids:
            sheet.write(row, 0, line.product_code or '', f_muted)
            sheet.write(row, 1, line.product_id.name or '', f_txt)
            sheet.write(row, 2, line.location_id.display_name or '', f_muted)
            sheet.write_number(row, 3, line.quantity or 0.0, f_qty)
            sheet.write(row, 4, line.uom_id.name or '', f_muted)
            row += 1

        if self.line_ids:
            sheet.write(row, 0, _("Total · %s produit(s)") % self.line_count, f_tot_lbl)
            sheet.write_blank(row, 1, None, f_tot_lbl)
            sheet.write_blank(row, 2, None, f_tot_lbl)
            sheet.write_number(row, 3, self.total_quantity or 0.0, f_tot_qty)
            sheet.write_blank(row, 4, None, f_tot_lbl)
            sheet.autofilter(header_row, 0, row - 1, 4)

        book.close()
        self.xlsx_file = base64.b64encode(output.getvalue())
        self.xlsx_filename = "Etat_stock_%s.xlsx" % self.report_date.strftime('%Y%m%d')
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s/%s/xlsx_file/%s?download=true' % (
                self._name, self.id, self.xlsx_filename),
            'target': 'self',
        }


class StockAtDateReportLine(models.TransientModel):
    _name = 'stock.at.date.report.line'
    _description = "Ligne de rapport d'état de stock à une date"
    _order = 'product_id, location_id'

    wizard_id = fields.Many2one(
        'stock.at.date.report.wizard', required=True, ondelete='cascade', index=True)
    product_id = fields.Many2one('product.product', string="Produit", required=True)
    product_code = fields.Char(related='product_id.default_code', string="Référence")
    categ_id = fields.Many2one(related='product_id.categ_id', string="Catégorie", store=True)
    location_id = fields.Many2one('stock.location', string="Emplacement", required=True)
    uom_id = fields.Many2one('uom.uom', string="UdM")
    quantity = fields.Float(string="Quantité", digits='Product Unit of Measure')
