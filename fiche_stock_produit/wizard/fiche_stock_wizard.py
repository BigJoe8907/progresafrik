# -*- coding: utf-8 -*-
"""Fiche de stock : reconstitution des mouvements d'un produit sur une période.

Principe : on définit un PÉRIMÈTRE d'emplacements (toute la société, un
entrepôt, ou un emplacement et ses enfants). Pour chaque produit :

* stock initial  = entrées − sorties du périmètre avant le début de période ;
* une ligne par mouvement entrant ou sortant du périmètre, avec le stock
  restant cumulé après ce mouvement ;
* stock final    = stock initial + entrées − sorties de la période.

Un mouvement dont le départ ET l'arrivée sont dans le périmètre (transfert
interne à l'entrepôt choisi, par exemple) ne change pas la quantité détenue :
il n'apparaît pas.
"""
import base64
import io
from datetime import datetime, time

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

# Au-delà, le rapport devient illisible et lourd : on demande de restreindre.
MAX_MOVE_LINES = 20000

# Libellé de repli quand aucun document d'origine n'est identifiable, déduit
# de l'emplacement situé hors du périmètre.
USAGE_LABELS = {
    'supplier': "Fournisseur",
    'customer': "Client",
    'production': "Production",
    'transit': "Transit",
}


class FicheStockWizard(models.TransientModel):
    _name = 'fiche.stock.wizard'
    _description = "Fiche de stock par produit"

    date_from = fields.Date(
        string="Du", required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(string="Au", required=True,
                          default=fields.Date.context_today)
    product_ids = fields.Many2many(
        'product.product', string="Produits",
        domain="[('is_storable', '=', True)]",
        help="Laissez vide pour prendre tous les produits ayant bougé sur la "
             "période (dans les catégories choisies, le cas échéant).")
    categ_ids = fields.Many2many('product.category', string="Catégories")
    warehouse_id = fields.Many2one('stock.warehouse', string="Entrepôt")
    location_id = fields.Many2one(
        'stock.location', string="Emplacement",
        domain="[('usage', '=', 'internal')]",
        help="Emplacement précis (ses sous-emplacements sont inclus). "
             "Prioritaire sur l'entrepôt ; vide = toute la société.")
    company_id = fields.Many2one('res.company', string="Société", required=True,
                                 default=lambda self: self.env.company)
    line_ids = fields.One2many('fiche.stock.line', 'wizard_id',
                               string="Lignes")

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for rec in self:
            if rec.date_from > rec.date_to:
                raise ValidationError(_("La date de début est postérieure à "
                                        "la date de fin."))

    # ------------------------------------------------------------ Périmètre
    def _scope_location_ids(self):
        """Emplacements internes composant le périmètre."""
        self.ensure_one()
        Location = self.env['stock.location']
        if self.location_id:
            locations = Location.search([('id', 'child_of', self.location_id.id)])
        elif self.warehouse_id:
            locations = Location.search(
                [('id', 'child_of', self.warehouse_id.view_location_id.id)])
        else:
            locations = Location.search([
                ('usage', '=', 'internal'),
                ('company_id', 'in', (self.company_id.id, False))])
        return locations.filtered(lambda l: l.usage == 'internal').ids

    def _scope_name(self):
        self.ensure_one()
        if self.location_id:
            return self.location_id.display_name
        if self.warehouse_id:
            return self.warehouse_id.display_name
        return self.company_id.display_name

    def _utc_bounds(self):
        """Bornes de la période en UTC (les dates sont saisies en heure
        locale, les mouvements sont stockés en UTC)."""
        self.ensure_one()
        tz = pytz.timezone(self.env.user.tz or 'UTC')
        start = tz.localize(datetime.combine(self.date_from, time.min))
        end = tz.localize(datetime.combine(self.date_to, time.max))
        return (start.astimezone(pytz.utc).replace(tzinfo=None),
                end.astimezone(pytz.utc).replace(tzinfo=None))

    # ------------------------------------------------------------- Produits
    def _target_products(self, loc_ids, start, end):
        """Produits à détailler : ceux demandés, sinon ceux qui ont bougé."""
        self.ensure_one()
        if self.product_ids:
            products = self.product_ids
            if self.categ_ids:
                products = products.filtered(
                    lambda p: p.categ_id in self.categ_ids)
            return products
        domain = [
            ('state', '=', 'done'), ('date', '<=', end),
            ('company_id', '=', self.company_id.id),
            '|', ('location_id', 'in', loc_ids),
            ('location_dest_id', 'in', loc_ids),
        ]
        if self.categ_ids:
            domain.append(('product_id.categ_id', 'child_of', self.categ_ids.ids))
        groups = self.env['stock.move.line']._read_group(
            domain, ['product_id'], ['__count'])
        products = self.env['product.product'].browse(
            [product.id for product, __ in groups])
        if not products:
            raise UserError(_("Aucun mouvement de stock sur cette période "
                              "pour « %s ».", self._scope_name()))
        return products

    # ------------------------------------------------------- Stock initial
    def _initial_quantities(self, products, loc_ids, start):
        """{product_id: quantité détenue juste avant le début de période}."""
        self.ensure_one()
        MoveLine = self.env['stock.move.line']
        base = [('state', '=', 'done'), ('date', '<', start),
                ('product_id', 'in', products.ids),
                ('company_id', '=', self.company_id.id)]
        initial = dict.fromkeys(products.ids, 0.0)
        for sign, domain in (
                (1.0, base + [('location_dest_id', 'in', loc_ids),
                              ('location_id', 'not in', loc_ids)]),
                (-1.0, base + [('location_id', 'in', loc_ids),
                               ('location_dest_id', 'not in', loc_ids)])):
            for product, qty in MoveLine._read_group(
                    domain, ['product_id'], ['quantity_product_uom:sum']):
                initial[product.id] = initial.get(product.id, 0.0) + sign * qty
        return initial

    # ------------------------------------------------------------ Génération
    def _origin_label(self, move_line, outside_location):
        """Document à l'origine de l'opération : bon de commande, commande
        client, caisse + ticket du point de vente, inventaire, rebut…

        Les champs de purchase / sale / point_of_sale sont testés avant
        usage : ces modules ne sont pas des dépendances de la fiche.
        """
        move = move_line.move_id
        picking = move_line.picking_id
        if 'purchase_line_id' in move._fields and move.purchase_line_id:
            return move.purchase_line_id.order_id.name
        if 'sale_line_id' in move._fields and move.sale_line_id:
            return move.sale_line_id.order_id.name
        if picking:
            if 'pos_order_id' in picking._fields and picking.pos_order_id:
                order = picking.pos_order_id
                caisse = order.session_id.config_id.name
                ticket = order.pos_reference or order.name
                return "%s – %s" % (caisse, ticket) if caisse else ticket
            if 'pos_session_id' in picking._fields and picking.pos_session_id:
                session = picking.pos_session_id
                caisse = session.config_id.name
                return "%s – %s" % (caisse, session.name) if caisse \
                    else session.name
            if 'purchase_id' in picking._fields and picking.purchase_id:
                return picking.purchase_id.name
            if 'sale_id' in picking._fields and picking.sale_id:
                return picking.sale_id.name
        if picking.origin or move.origin:
            return picking.origin or move.origin
        if move.is_inventory:
            return _("Ajustement d'inventaire")
        if outside_location.usage == 'inventory':
            is_scrap = 'scrap_location' in outside_location._fields \
                and outside_location.scrap_location
            return _("Rebut") if is_scrap else _("Ajustement d'inventaire")
        return USAGE_LABELS.get(outside_location.usage,
                                outside_location.display_name)

    def _generate_lines(self):
        self.ensure_one()
        self.line_ids.unlink()
        loc_ids = self._scope_location_ids()
        if not loc_ids:
            raise UserError(_("Aucun emplacement interne dans le périmètre "
                              "choisi."))
        start, end = self._utc_bounds()
        products = self._target_products(loc_ids, start, end)
        initial = self._initial_quantities(products, loc_ids, start)

        MoveLine = self.env['stock.move.line']
        domain = [
            ('state', '=', 'done'),
            ('date', '>=', start), ('date', '<=', end),
            ('product_id', 'in', products.ids),
            ('company_id', '=', self.company_id.id),
            '|', ('location_id', 'in', loc_ids),
            ('location_dest_id', 'in', loc_ids),
        ]
        count = MoveLine.search_count(domain)
        if count > MAX_MOVE_LINES:
            raise UserError(_(
                "%(n)d mouvements sur cette sélection : c'est trop pour une "
                "fiche lisible. Restreignez la période, les produits ou "
                "l'emplacement.", n=count))
        move_lines = MoveLine.search(domain, order='date, id')

        scope = set(loc_ids)
        by_product = {product: [] for product in products}
        for ml in move_lines:
            src_in = ml.location_id.id in scope
            dest_in = ml.location_dest_id.id in scope
            if src_in == dest_in:
                # Mouvement interne au périmètre (ou totalement extérieur) :
                # la quantité détenue ne change pas.
                continue
            qty = ml.quantity_product_uom
            if not qty:
                continue
            outside = ml.location_id if dest_in else ml.location_dest_id
            # Emplacement affiché : celui du périmètre — là où le produit est
            # entré, ou d'où il est sorti.
            inside = ml.location_dest_id if dest_in else ml.location_id
            by_product.setdefault(ml.product_id, []).append({
                'line_type': 'move',
                'product_id': ml.product_id.id,
                'product_uom_id': ml.product_id.uom_id.id,
                'date': ml.date,
                'origin': self._origin_label(ml, outside),
                'reference': ml.reference or ml.picking_id.name or '',
                'partner_id': (ml.picking_id.partner_id
                               or ml.move_id.partner_id).id or False,
                'location_id': inside.id,
                'lot_id': ml.lot_id.id or False,
                'qty_in': qty if dest_in else 0.0,
                'qty_out': qty if src_in else 0.0,
                'company_id': self.company_id.id,
            })

        vals = []
        for product in products:
            moves = by_product.get(product, [])
            balance = initial.get(product.id, 0.0)
            if not moves and not balance:
                continue
            vals.append({
                'wizard_id': self.id, 'sequence': 0, 'line_type': 'initial',
                'product_id': product.id, 'product_uom_id': product.uom_id.id,
                'date': start, 'origin': _("Stock initial"),
                'balance': balance, 'company_id': self.company_id.id,
            })
            for index, move in enumerate(moves, start=1):
                balance += move['qty_in'] - move['qty_out']
                move.update({'wizard_id': self.id, 'sequence': index,
                             'balance': balance})
                vals.append(move)
            vals.append({
                'wizard_id': self.id, 'sequence': MAX_MOVE_LINES + 1,
                'line_type': 'final', 'product_id': product.id,
                'product_uom_id': product.uom_id.id, 'date': end,
                'origin': _("Stock final"),
                'qty_in': sum(m['qty_in'] for m in moves),
                'qty_out': sum(m['qty_out'] for m in moves),
                'balance': balance, 'company_id': self.company_id.id,
            })
        if not vals:
            raise UserError(_("Aucun stock ni mouvement à afficher pour cette "
                              "sélection."))
        self.env['fiche.stock.line'].create(vals)

    # ------------------------------------------------------ Regroupement PDF
    def _grouped_lines(self):
        """Lignes regroupées par produit, pour le rapport PDF :
        [{'product', 'initial', 'moves', 'final'}]."""
        self.ensure_one()
        grouped = {}
        for line in self.line_ids:
            data = grouped.setdefault(line.product_id, {
                'product': line.product_id, 'initial': False,
                'moves': self.env['fiche.stock.line'], 'final': False})
            if line.line_type == 'initial':
                data['initial'] = line
            elif line.line_type == 'final':
                data['final'] = line
            else:
                data['moves'] |= line
        return sorted(grouped.values(),
                      key=lambda d: d['product'].display_name or '')

    def _report_title(self):
        self.ensure_one()
        return _("Fiche de stock — %(scope)s", scope=self._scope_name())

    # --------------------------------------------------------------- Actions
    def action_print_pdf(self):
        self.ensure_one()
        if not self.line_ids:
            self._generate_lines()
        return self.env.ref(
            'fiche_stock_produit.action_report_fiche_stock').report_action(self)

    def action_show(self):
        self.ensure_one()
        self._generate_lines()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Fiche de stock — %(scope)s (du %(d1)s au %(d2)s)",
                      scope=self._scope_name(),
                      d1=self.date_from.strftime('%d/%m/%Y'),
                      d2=self.date_to.strftime('%d/%m/%Y')),
            'res_model': 'fiche.stock.line',
            'view_mode': 'list',
            'domain': [('wizard_id', '=', self.id)],
            'context': {'search_default_group_product': 1, 'create': False},
            'target': 'current',
        }

    # ----------------------------------------------------------- Export Excel
    def _xlsx_formats(self, workbook):
        """Palette du classeur : entrées en vert, sorties en rouge, blocs de
        produit et lignes de total mises en évidence."""
        border = {'border': 1, 'border_color': '#D0D5DA'}
        qty = dict(border, num_format='#,##0.00', align='right')
        return {
            'title': workbook.add_format({'bold': True, 'font_size': 15,
                                          'font_color': '#714B67'}),
            'subtitle': workbook.add_format({'font_size': 11,
                                             'font_color': '#6C757D'}),
            'head': workbook.add_format(dict(
                border, bold=True, bg_color='#714B67', font_color='#FFFFFF',
                align='center', valign='vcenter', text_wrap=True)),
            'product': workbook.add_format({
                'bold': True, 'bg_color': '#F1F3F5', 'font_color': '#333333',
                'border': 1, 'border_color': '#D0D5DA', 'indent': 1}),
            'cell': workbook.add_format(border),
            'date': workbook.add_format(dict(
                border, num_format='dd/mm/yyyy hh:mm')),
            'muted': workbook.add_format(dict(border, font_color='#6C757D',
                                              italic=True)),
            'qty_in': workbook.add_format(dict(qty, font_color='#1E7E34',
                                               bold=True)),
            'qty_out': workbook.add_format(dict(qty, font_color='#C0392B',
                                                bold=True)),
            'balance': workbook.add_format(dict(qty, bold=True)),
            'initial_cell': workbook.add_format(dict(
                border, bg_color='#EEF2FF', italic=True)),
            'initial_qty': workbook.add_format(dict(
                qty, bg_color='#EEF2FF', bold=True)),
            'final_cell': workbook.add_format(dict(
                border, bg_color='#E8F5E9', bold=True)),
            'final_in': workbook.add_format(dict(
                qty, bg_color='#E8F5E9', font_color='#1E7E34', bold=True)),
            'final_out': workbook.add_format(dict(
                qty, bg_color='#E8F5E9', font_color='#C0392B', bold=True)),
            'final_balance': workbook.add_format(dict(
                qty, bg_color='#E8F5E9', bold=True)),
        }

    def _local_naive(self, value):
        """Datetime UTC -> heure locale sans fuseau (xlsxwriter le refuse)."""
        return fields.Datetime.context_timestamp(self, value).replace(tzinfo=None)

    def action_export_xlsx(self):
        self.ensure_one()
        if not self.line_ids:
            self._generate_lines()
        try:
            import xlsxwriter
        except ImportError:
            raise UserError(_("La librairie xlsxwriter n'est pas disponible."))

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet("Fiche de stock")
        fmt = self._xlsx_formats(workbook)
        headers = ["Date", "Référence origine", "Référence mouvement",
                   "Emplacement", "Entrée", "Sortie", "Stock restant"]
        widths = [17, 30, 24, 26, 13, 13, 15]
        for col, width in enumerate(widths):
            sheet.set_column(col, col, width)

        sheet.write(0, 0, self._report_title(), fmt['title'])
        sheet.write(1, 0, _("Du %(d1)s au %(d2)s",
                            d1=self.date_from.strftime('%d/%m/%Y'),
                            d2=self.date_to.strftime('%d/%m/%Y')),
                    fmt['subtitle'])
        head_row = 3
        for col, title in enumerate(headers):
            sheet.write(head_row, col, title, fmt['head'])
        sheet.freeze_panes(head_row + 1, 0)
        sheet.set_row(head_row, 26)

        row = head_row + 1
        last_col = len(headers) - 1
        for group in self._grouped_lines():
            product = group['product']
            label = product.display_name
            if product.uom_id:
                label = "%s  (%s)" % (label, product.uom_id.name)
            sheet.merge_range(row, 0, row, last_col, label, fmt['product'])
            row += 1

            initial = group['initial']
            if initial:
                sheet.merge_range(row, 0, row, 3,
                                  _("Stock initial"), fmt['initial_cell'])
                sheet.write_blank(row, 4, None, fmt['initial_cell'])
                sheet.write_blank(row, 5, None, fmt['initial_cell'])
                sheet.write_number(row, 6, initial.balance or 0.0,
                                   fmt['initial_qty'])
                row += 1

            for line in group['moves']:
                if line.date:
                    sheet.write_datetime(row, 0, self._local_naive(line.date),
                                         fmt['date'])
                else:
                    sheet.write_blank(row, 0, None, fmt['cell'])
                sheet.write(row, 1, line.origin or '', fmt['cell'])
                sheet.write(row, 2, line.reference or '', fmt['muted'])
                sheet.write(row, 3, line.location_id.display_name or '',
                            fmt['cell'])
                if line.qty_in:
                    sheet.write_number(row, 4, line.qty_in, fmt['qty_in'])
                else:
                    sheet.write_blank(row, 4, None, fmt['cell'])
                if line.qty_out:
                    sheet.write_number(row, 5, line.qty_out, fmt['qty_out'])
                else:
                    sheet.write_blank(row, 5, None, fmt['cell'])
                sheet.write_number(row, 6, line.balance or 0.0, fmt['balance'])
                row += 1

            final = group['final']
            if final:
                sheet.merge_range(row, 0, row, 3,
                                  _("Stock final"), fmt['final_cell'])
                sheet.write_number(row, 4, final.qty_in or 0.0, fmt['final_in'])
                sheet.write_number(row, 5, final.qty_out or 0.0,
                                   fmt['final_out'])
                sheet.write_number(row, 6, final.balance or 0.0,
                                   fmt['final_balance'])
                row += 1
            row += 1  # ligne vide entre deux produits

        sheet.autofilter(head_row, 0, head_row, last_col)
        workbook.close()
        attachment = self.env['ir.attachment'].create({
            'name': "Fiche_stock_%s_%s.xlsx" % (self.date_from, self.date_to),
            'type': 'binary',
            'datas': base64.b64encode(output.getvalue()),
            'mimetype': 'application/vnd.openxmlformats-officedocument.'
                        'spreadsheetml.sheet',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'new',
        }

