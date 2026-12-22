# -*- coding: utf-8 -*-
import base64
import io
import xlsxwriter
import datetime
from odoo import models, fields, api, _
from odoo.exceptions import UserError

class SalesPosReportWizard(models.TransientModel):
    _name = 'sales.pos.report.wizard'
    _description = 'Assistant de Rapport Ventes & POS'

    start_date = fields.Date(string='Date de début', required=False, default=fields.Date.context_today)
    end_date = fields.Date(string='Date de fin', required=False, default=fields.Date.context_today)
    email_recipients = fields.Char(string='Emails des Destinataires', required=True)
    report_line_ids = fields.Many2many('sale.pos.unified.report', string='Lignes du Rapport')
    report_type = fields.Selection([
        ('details', 'Détails Uniquement'),
        ('daily', 'Rapport Journalier'),
        ('weekly', 'Rapport Hebdomadaire'),
        ('monthly', 'Rapport Mensuel'),
        ('all', 'Rapport Complet')
    ], string='Type de Rapport', default='all')

    def _get_report_data(self):
        """Fetch data from the reporting model based on dates or selected records."""
        if self.report_line_ids:
            return self.report_line_ids
            
        domain = [
            ('date', '>=', self.start_date),
            ('date', '<=', self.end_date)
        ]
        return self.env['sale.pos.unified.report'].search(domain)

    def _generate_excel(self):
        """Generate Excel file conditionally based on report_type."""
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        
        # Formats
        header_fmt = workbook.add_format({'bold': True, 'bg_color': '#f2f2f2', 'border': 1, 'align': 'center'})
        date_fmt = workbook.add_format({'num_format': 'dd/mm/yyyy', 'border': 1, 'align': 'center'})
        num_fmt = workbook.add_format({'num_format': '#,##0.00', 'border': 1})
        bold_num_fmt = workbook.add_format({'num_format': '#,##0.00', 'border': 1, 'bold': True})
        text_fmt = workbook.add_format({'border': 1})
        percent_fmt = workbook.add_format({'num_format': '0.00%', 'border': 1})
        total_fmt = workbook.add_format({'bold': True, 'bg_color': '#f2f2f2', 'border': 1, 'align': 'center', 'num_format': '#,##0.00'})
        
        ref_date = self.end_date or fields.Date.today()
        company = self.env.company

        # 1. DETAILS SHEET (Always included for all report types except maybe 'details' as redundant, but let's be safe)
        detail_lines = self._get_report_data()
        self._write_details_sheet(workbook, detail_lines, header_fmt, date_fmt, num_fmt, text_fmt, total_fmt)

        # 2. DAILY DATA
        if self.report_type in ('daily', 'all'):
            daily_domain = [('date', '>=', ref_date), ('date', '<=', ref_date)]
            daily_lines = self.env['sale.pos.unified.report'].search(daily_domain)
            self._write_daily_sheet(workbook, daily_lines, ref_date, header_fmt, date_fmt, num_fmt, text_fmt, bold_num_fmt)

        # 3. WEEKLY DATA
        if self.report_type in ('weekly', 'all'):
            start_week = ref_date - datetime.timedelta(days=ref_date.weekday())
            end_week = start_week + datetime.timedelta(days=6)
            weekly_domain = [('date', '>=', start_week), ('date', '<=', end_week)]
            weekly_lines = self.env['sale.pos.unified.report'].search(weekly_domain)
            self._write_weekly_sheet(workbook, weekly_lines, start_week, end_week, header_fmt, date_fmt, num_fmt, text_fmt, bold_num_fmt, company)

        # 4. MONTHLY DATA
        if self.report_type in ('monthly', 'all'):
            start_month = ref_date.replace(day=1)
            next_month = (start_month + datetime.timedelta(days=32)).replace(day=1)
            end_month = next_month - datetime.timedelta(days=1)
            monthly_domain = [('date', '>=', start_month), ('date', '<=', end_month)]
            monthly_lines = self.env['sale.pos.unified.report'].search(monthly_domain)
            self._write_monthly_sheet(workbook, monthly_lines, start_month, end_month, header_fmt, date_fmt, num_fmt, text_fmt, percent_fmt, bold_num_fmt, company)

        # 5. GLOBAL STOCK SHEET (Requested: All products, with cost, no virtual qty)
        self._write_stock_sheet(workbook, header_fmt, num_fmt, text_fmt)

        workbook.close()
        return base64.b64encode(output.getvalue())

    def _write_details_sheet(self, wb, lines, h_fmt, d_fmt, n_fmt, t_fmt, tot_fmt):
        sheet = wb.add_worksheet('Détail des Ventes')
        
        # Headers
        headers = [
            'Date', 'Commande', 'Source', 'Entrepôt', 'ID Vendeur', 'Vendeur', 'Réf Client', 'Client', 'Étiquettes Client', 
            'Catégorie', 'Produit', 'Quantité Vendue', 'Qté en Stock', 'Prix Unitaire', 'Total HT', 'Total TTC'
        ]
        for col, header in enumerate(headers):
            sheet.write(0, col, header, h_fmt)
            sheet.set_column(col, col, 15)

        # Data
        row = 1
        for line in lines:
            sheet.write_datetime(row, 0, line.date, d_fmt)
            sheet.write(row, 1, line.order_name or '', t_fmt)
            sheet.write(row, 2, dict(line._fields['source'].selection).get(line.source) or line.source, t_fmt)
            sheet.write(row, 3, line.warehouse_id.name or '', t_fmt)
            sheet.write(row, 4, line.seller_ref or '', t_fmt)
            sheet.write(row, 5, line.seller_name or '', t_fmt)
            sheet.write(row, 6, line.partner_ref or '', t_fmt)
            sheet.write(row, 7, line.partner_id.name or '', t_fmt)
            sheet.write(row, 8, line.partner_tags or '', t_fmt)
            sheet.write(row, 9, line.category_id.display_name or '', t_fmt)
            sheet.write(row, 10, line.product_id.display_name or '', t_fmt)
            sheet.write(row, 11, line.product_uom_qty, t_fmt)
            sheet.write(row, 12, line.qty_available, t_fmt)
            sheet.write(row, 13, line.price_unit, n_fmt)
            sheet.write(row, 14, line.price_subtotal, n_fmt)
            sheet.write(row, 15, line.price_total, n_fmt)
            row += 1

        # Totals
        sheet.write(row, 10, "TOTAL", h_fmt) # 'Produit' column
        sheet.write(row, 11, sum(lines.mapped('product_uom_qty')), tot_fmt)
        sheet.write(row, 13, sum(lines.mapped('price_unit')), tot_fmt)
        sheet.write(row, 14, sum(lines.mapped('price_subtotal')), tot_fmt)
        sheet.write(row, 15, sum(lines.mapped('price_total')), tot_fmt)

    def _write_daily_sheet(self, wb, lines, date, h_fmt, d_fmt, n_fmt, t_fmt, bn_fmt):
        sheet = wb.add_worksheet('Etat Journalier')
        sheet.set_column('A:A', 20) # Produit
        sheet.set_column('B:C', 15) # Metrics
        sheet.set_column('E:G', 15) # Stocks
        
        row = 0
        sheet.write(row, 0, f"Rapport Journalier: {date}", h_fmt)
        row += 2

        # A. Ventes journalières par références
        sheet.write(row, 0, "Ventes par Référence", h_fmt)
        sheet.write(row, 1, "Qté Bouteilles", h_fmt)
        sheet.write(row, 2, "Chiffre d'Affaires", h_fmt)
        row += 1
        
        # Group by Product
        product_stats = {}
        for line in lines:
            p = line.product_id
            if p not in product_stats:
                product_stats[p] = {'qty': 0, 'total': 0}
            product_stats[p]['qty'] += line.product_uom_qty
            product_stats[p]['total'] += line.price_total

        for p, stats in product_stats.items():
            sheet.write(row, 0, p.display_name, t_fmt)
            sheet.write(row, 1, stats['qty'], n_fmt)
            sheet.write(row, 2, stats['total'], n_fmt)
            row += 1
        
        # Totals
        sheet.write(row, 0, "TOTAL", h_fmt)
        sheet.write(row, 1, sum(s['qty'] for s in product_stats.values()), bn_fmt)
        sheet.write(row, 2, sum(s['total'] for s in product_stats.values()), bn_fmt)
        
        row += 3
        
        # B. CA par tranche horaire (Hourly)
        sheet.write(row, 0, "CA par Heure", h_fmt)
        sheet.write(row, 1, "Montant", h_fmt)
        row += 1
        
        hourly_stats = {}
        for line in lines:
            # line.date is UTC, ideally needs timezone conversion but keeping simple for now
            hour = line.date.hour + 1 # Simple offset for UTC+1 (West Africa/Europe often) 
            # Ideally use user timezone
            k = f"{hour}h - {hour+1}h"
            hourly_stats[k] = hourly_stats.get(k, 0) + line.price_total
            
        for k in sorted(hourly_stats.keys()):
            sheet.write(row, 0, k, t_fmt)
            sheet.write(row, 1, hourly_stats[k], n_fmt)
            row += 1

    def _write_stock_sheet(self, wb, h_fmt, n_fmt, t_fmt):
        sheet = wb.add_worksheet('Stock Global')
        sheet.set_column('A:A', 35) # Produit
        sheet.set_column('B:D', 18) # Metrics
        
        headers = ['Produit', 'Coût Unitaire', 'Quantité en Stock', 'Valeur Stock (Coût)']
        for col, header in enumerate(headers):
            sheet.write(0, col, header, h_fmt)

        # Fetch all products that are storable/tracked (Odoo 18/19 uses is_storable)
        domain = [('type', '!=', 'service')]
        if 'is_storable' in self.env['product.product']._fields:
            domain = [('is_storable', '=', True)]
        
        products = self.env['product.product'].search(domain, order='name asc')

        row = 1
        for p in products:
            qty = p.qty_available
            cost = p.standard_price
            val = qty * cost
            
            sheet.write(row, 0, p.display_name, t_fmt)
            sheet.write(row, 1, cost, n_fmt)
            sheet.write(row, 2, qty, n_fmt)
            sheet.write(row, 3, val, n_fmt)
            row += 1

    def _write_weekly_sheet(self, wb, lines, start, end, h_fmt, d_fmt, n_fmt, t_fmt, bn_fmt, company):
        sheet = wb.add_worksheet('Etat Hebdomadaire')
        sheet.set_column('A:D', 18)
        row = 0
        sheet.write(row, 0, f"Semaine du {start} au {end}", h_fmt)
        row += 2
        
        # A. Ventes par Typologie Client (Tags)
        sheet.write(row, 0, "Typologie Client", h_fmt)
        sheet.write(row, 1, "CA Total", h_fmt)
        row += 1
        
        tag_stats = {}
        for line in lines:
            tag = line.partner_tags or "Autres"
            tag_stats[tag] = tag_stats.get(tag, 0) + line.price_total
            
        for tag, total in tag_stats.items():
            sheet.write(row, 0, tag, t_fmt)
            sheet.write(row, 1, total, n_fmt)
            row += 1
            
        row += 3
        
        # B. Ventes par Catégorie (Rouge, Blanc, etc based on Category)
        sheet.write(row, 0, "Catégorie Produit", h_fmt)
        sheet.write(row, 1, "Qté", h_fmt)
        sheet.write(row, 2, "CA", h_fmt)
        row += 1
        
        cat_stats = {}
        for line in lines:
            c = line.category_id.display_name
            if c not in cat_stats: cat_stats[c] = {'qty': 0, 'total': 0}
            cat_stats[c]['qty'] += line.product_uom_qty
            cat_stats[c]['total'] += line.price_total
            
        for c, stats in cat_stats.items():
            sheet.write(row, 0, c, t_fmt)
            sheet.write(row, 1, stats['qty'], n_fmt)
            sheet.write(row, 2, stats['total'], n_fmt)
            row += 1
            
        row += 3
        
        # C. Récapitulatif Hebdomadaire
        realized = sum(lines.mapped('price_total'))
        sheet.write(row, 0, "CA Total Semaine", h_fmt)
        sheet.write(row, 1, realized, bn_fmt)
        
        row += 3
        
        # D. Evolution Lundi-Dimanche
        sheet.write(row, 0, "Jour", h_fmt)
        sheet.write(row, 1, "CA Journalier", h_fmt)
        row += 1
        
        # Initialize all days
        days = {i: 0 for i in range(7)} # 0=Mon, 6=Sun
        day_names = ['Lundi', 'Mardi', 'Mercredi', 'Jeudi', 'Vendredi', 'Samedi', 'Dimanche']
        
        for line in lines:
            days[line.date.weekday()] += line.price_total
            
        for i in range(7):
            sheet.write(row, 0, day_names[i], t_fmt)
            sheet.write(row, 1, days[i], n_fmt)
            row += 1

    def _write_monthly_sheet(self, wb, lines, start, end, h_fmt, d_fmt, n_fmt, t_fmt, p_fmt, bn_fmt, company):
        sheet = wb.add_worksheet('Rapport Mensuel')
        sheet.set_column('A:E', 18)
        row = 0
        sheet.write(row, 0, f"Mois: {start.strftime('%B %Y')}", h_fmt)
        row += 2
        
        # A. Top 10 Ventes
        sheet.write(row, 0, "Top 10 Produits (Qté)", h_fmt)
        sheet.write(row, 1, "Qté", h_fmt)
        row += 1
        
        prod_stats = {}
        for line in lines:
            p = line.product_id.display_name
            prod_stats[p] = prod_stats.get(p, 0) + line.product_uom_qty
            
        top_10 = sorted(prod_stats.items(), key=lambda x: x[1], reverse=True)[:10]
        for p, qty in top_10:
            sheet.write(row, 0, p, t_fmt)
            sheet.write(row, 1, qty, n_fmt)
            row += 1
            
        row += 3
        
        # B. Poids des Catégories
        total_revenue = sum(lines.mapped('price_total')) or 1.0 # Avoid div/0
        
        sheet.write(row, 0, "Catégorie", h_fmt)
        sheet.write(row, 1, "CA", h_fmt)
        sheet.write(row, 2, "Poids %", h_fmt)
        row += 1
        
        cat_rev = {}
        for line in lines:
            c = line.category_id.display_name
            cat_rev[c] = cat_rev.get(c, 0) + line.price_total
            
        for c, rev in cat_rev.items():
            sheet.write(row, 0, c, t_fmt)
            sheet.write(row, 1, rev, n_fmt)
            sheet.write(row, 2, rev / total_revenue, p_fmt)
            row += 1
            
        row += 3
        
        # C. Récapitulatif Mensuel
        realized = total_revenue
        sheet.write(row, 0, "CA Total Mois", h_fmt)
        sheet.write(row, 1, realized, bn_fmt)
        row += 3
        
        # D. CA par Vendeur
        sheet.write(row, 0, "Vendeur", h_fmt)
        sheet.write(row, 1, "CA Généré", h_fmt)
        row += 1
        
        seller_stats = {}
        for line in lines:
            # Use seller_name (added previously) or user_id name
            seller = line.seller_name or line.user_id.name or 'Indéfini'
            seller_stats[seller] = seller_stats.get(seller, 0) + line.price_total
            
        for seller, total in seller_stats.items():
            sheet.write(row, 0, seller, t_fmt)
            sheet.write(row, 1, total, n_fmt)
            row += 1

    def action_send_email(self):
        """Generate Excel and send email to selected recipients."""
        self.ensure_one()
        if not self.email_recipients:
            raise UserError(_("Veuillez saisir au moins un email destinataire."))

        # Generate Excel
        excel_content = self._generate_excel()
        if self.report_line_ids:
            filename = f"Rapport_Selection_Ventes_POS_{fields.Date.today()}.xlsx"
        else:
            filename = f"Rapport_Ventes_POS_{self.start_date}_{self.end_date}.xlsx"
        
        # Create Attachment
        attachment = self.env['ir.attachment'].create({
            'name': filename,
            'type': 'binary',
            'datas': excel_content,
            'res_model': 'sales.pos.report.wizard',
            'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        })

        # Send Email
        subject = f"Rapport des Ventes Centralisé ({self.start_date} au {self.end_date})"
        body = f"""
        <p>Bonjour,</p>
        <p>Veuillez trouver ci-joint le rapport des ventes unifié pour la période du <b>{self.start_date}</b> au <b>{self.end_date}</b>.</p>
        <p>Cordialement,<br/>Le Système</p>
        """
        
        mail_values = {
            'subject': subject,
            'body_html': body,
            'email_to': self.email_recipients,
            'attachment_ids': [(6, 0, [attachment.id])]
        }
        
        self.env['mail.mail'].create(mail_values).send()
        
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Succès'),
                'message': _('Le rapport a été envoyé par email avec succès.'),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            }
        }
