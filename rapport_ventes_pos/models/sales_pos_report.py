# -*- coding: utf-8 -*-
from odoo import models, fields, api, tools
import datetime

class SalePosUnifiedReport(models.Model):
    _name = "sale.pos.unified.report"
    _description = "Rapport Unifié Ventes et POS"
    _auto = False
    _order = 'date desc'

    date = fields.Datetime(string='Date', readonly=True)
    order_name = fields.Char(string='Commande', readonly=True)
    product_id = fields.Many2one('product.product', string='Produit', readonly=True)
    product_ref = fields.Char(string='Réf Produit', readonly=True)
    category_id = fields.Many2one('product.category', string='Catégorie', readonly=True)
    partner_id = fields.Many2one('res.partner', string='Client', readonly=True)
    partner_ref = fields.Char(string='Réf Client', readonly=True)
    partner_tags = fields.Char(string='Étiquettes Client', readonly=True)
    seller_ref = fields.Char(string='ID Vendeur', readonly=True)
    seller_name = fields.Char(string='Vendeur', readonly=True)
    user_id = fields.Many2one('res.users', string='Vendeur (User)', readonly=True)
    warehouse_id = fields.Many2one('stock.warehouse', string='Entrepôt', readonly=True)
    product_uom_qty = fields.Float(string='Quantité Vendue', readonly=True)
    qty_available = fields.Float(string='Qté en Stock', readonly=True)
    price_unit = fields.Float(string='Prix Unitaire', readonly=True)
    discount = fields.Float(string='Remise (%)', readonly=True)
    price_subtotal = fields.Float(string='Total HT', readonly=True)
    price_tax = fields.Float(string='Montant Taxe', readonly=True)
    price_total = fields.Float(string='Total TTC', readonly=True)
    margin = fields.Float(string='Marge', readonly=True)
    source = fields.Selection([
        ('sale', 'Ventes standard'),
        ('pos', 'Point de Vente')
    ], string='Source', readonly=True)

    @api.model
    def _cron_send_report(self, force=False):
        """Cron job to send reports based on company settings. Handles multiple frequencies."""
        today = fields.Date.context_today(self)
        companies = self.env.companies if force else self.env['res.company'].search([])
        
        for company in companies:
            recipients = company.unified_report_emails
            if not recipients:
                continue

            # Check each frequency independently
            frequencies_to_send = []
            
            # Daily
            if force or company.report_daily_enabled:
                # For daily, we send today's data (or whatever force implies)
                frequencies_to_send.append(('daily', today, today))
            
            # Weekly (Send on Monday for previous week)
            if not force and company.report_weekly_enabled and today.weekday() == 0:
                start_week = today - datetime.timedelta(days=7)
                end_week = today - datetime.timedelta(days=1)
                frequencies_to_send.append(('weekly', start_week, end_week))
            
            # Monthly (Send on 1st for previous month)
            if not force and company.report_monthly_enabled and today.day == 1:
                last_month = today - datetime.timedelta(days=1)
                start_month = last_month.replace(day=1)
                end_month = last_month
                frequencies_to_send.append(('monthly', start_month, end_month))

            for freq_type, start, end in frequencies_to_send:
                wizard = self.env['sales.pos.report.wizard'].with_company(company).create({
                    'start_date': start,
                    'end_date': end,
                    'email_recipients': recipients,
                    'report_type': freq_type
                })
                wizard.action_send_email()

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        
        # Check if hr_employee table exists
        self.env.cr.execute("SELECT 1 FROM information_schema.tables WHERE table_name = 'hr_employee'")
        has_hr_employee = bool(self.env.cr.fetchone())
        
        pos_seller_ref = "COALESCE(he.id::text, ru.id::text)" if has_hr_employee else "ru.id::text"
        pos_seller_name = "COALESCE(he.name, rp_user.name)" if has_hr_employee else "rp_user.name"
        pos_hr_join = "LEFT JOIN hr_employee he ON po.employee_id = he.id" if has_hr_employee else ""

        self.env.cr.execute("""
            CREATE OR REPLACE VIEW %s AS (
                SELECT
                    row_number() OVER () AS id,
                    date,
                    order_name,
                    product_id,
                    product_ref,
                    category_id,
                    partner_id,
                    partner_ref,
                    partner_tags,
                    seller_ref,
                    seller_name,
                    user_id,
                    company_id,
                    warehouse_id,
                    product_uom_qty,
                    qty_available,
                    price_unit,
                    discount,
                    price_subtotal,
                    price_tax,
                    price_total,
                    margin,
                    source
                FROM (
                    -- Standard Sales
                    SELECT
                        so.date_order AS date,
                        so.name AS order_name,
                        sol.product_id,
                        pp.default_code AS product_ref,
                        pt.categ_id AS category_id,
                        so.partner_id,
                        rp.ref AS partner_ref,
                        (SELECT string_agg(COALESCE(rc.name->>'en_US', rc.name->>'fr_BE', rc.name->>'fr_FR', rc.name::text), ', ') 
                         FROM res_partner_res_partner_category_rel rel 
                         JOIN res_partner_category rc ON rel.category_id = rc.id 
                         WHERE rel.partner_id = so.partner_id) AS partner_tags,
                        ru.id::text AS seller_ref,
                        rp_user.name AS seller_name,
                        so.user_id,
                        so.company_id,
                        so.warehouse_id,
                        sol.product_uom_qty,
                        (SELECT SUM(quantity) FROM stock_quant WHERE product_id = sol.product_id AND company_id = so.company_id) AS qty_available,
                        sol.price_unit,
                        sol.discount,
                        sol.price_subtotal,
                        (sol.price_total - sol.price_subtotal) AS price_tax,
                        sol.price_total,
                        (sol.price_subtotal - (COALESCE((pp.standard_price->>so.company_id::text)::numeric, 0) * sol.product_uom_qty)) AS margin,
                        'sale'::text AS source
                    FROM sale_order_line sol
                    JOIN sale_order so ON sol.order_id = so.id
                    JOIN res_partner rp ON so.partner_id = rp.id
                    LEFT JOIN res_users ru ON so.user_id = ru.id
                    LEFT JOIN res_partner rp_user ON ru.partner_id = rp_user.id
                    JOIN product_product pp ON sol.product_id = pp.id
                    JOIN product_template pt ON pp.product_tmpl_id = pt.id
                    LEFT JOIN pos_order_line pol_exists ON sol.id = pol_exists.sale_order_line_id
                    WHERE so.state NOT IN ('draft', 'cancel')
                    AND pol_exists.id IS NULL
                    
                    UNION ALL
                    
                    -- POS Sales
                    SELECT
                        po.date_order AS date,
                        po.name AS order_name,
                        pol.product_id,
                        pp.default_code AS product_ref,
                        pt.categ_id AS category_id,
                        po.partner_id,
                        rp.ref AS partner_ref,
                        (SELECT string_agg(COALESCE(rc.name->>'en_US', rc.name->>'fr_BE', rc.name->>'fr_FR', rc.name::text), ', ') 
                         FROM res_partner_res_partner_category_rel rel 
                         JOIN res_partner_category rc ON rel.category_id = rc.id 
                         WHERE rel.partner_id = po.partner_id) AS partner_tags,
                         %s AS seller_ref,
                         %s AS seller_name,
                        po.user_id,
                        po.company_id,
                        (SELECT warehouse_id FROM stock_picking_type WHERE id = pc.picking_type_id) AS warehouse_id,
                        pol.qty AS product_uom_qty,
                        (SELECT SUM(quantity) FROM stock_quant WHERE product_id = pol.product_id AND company_id = po.company_id) AS qty_available,
                        pol.price_unit,
                        pol.discount,
                        pol.price_subtotal,
                        (pol.price_subtotal_incl - pol.price_subtotal) AS price_tax,
                        pol.price_subtotal_incl AS price_total,
                        (pol.price_subtotal - (COALESCE((pp.standard_price->>po.company_id::text)::numeric, 0) * pol.qty)) AS margin,
                        'pos'::text AS source
                    FROM pos_order_line pol
                    JOIN pos_order po ON pol.order_id = po.id
                    JOIN res_partner rp ON po.partner_id = rp.id
                    JOIN pos_session ps ON po.session_id = ps.id
                    JOIN pos_config pc ON ps.config_id = pc.id
                    %s
                    LEFT JOIN res_users ru ON po.user_id = ru.id
                    LEFT JOIN res_partner rp_user ON ru.partner_id = rp_user.id
                    JOIN product_product pp ON pol.product_id = pp.id
                    JOIN product_template pt ON pp.product_tmpl_id = pt.id
                    WHERE po.state NOT IN ('draft', 'cancel')
                ) AS final_query
            )
        """ % (self._table, pos_seller_ref, pos_seller_name, pos_hr_join))
