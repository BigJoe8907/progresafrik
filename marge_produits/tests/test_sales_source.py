# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import fields
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSalesSource(TransactionCase):
    """La marge se calcule sur la caisse, les commandes de vente, ou les deux."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({'name': 'Societe marge'})
        cls.env.user.company_ids |= cls.company
        cls.env = cls.env(context=dict(
            cls.env.context, allowed_company_ids=cls.company.ids))
        cls.company = cls.company.with_env(cls.env)
        cls.today = fields.Date.context_today(cls.company)
        cls.unit = cls.env.ref('uom.product_uom_unit')
        cls.carton = cls.env['uom.uom'].create({
            'name': 'Carton de 12 test', 'relative_factor': 12.0,
            'relative_uom_id': cls.unit.id})
        cls.partner = cls.env['res.partner'].create({'name': 'Client'})
        cls.product = cls.env['product.product'].create({
            'name': 'Article', 'is_storable': True, 'uom_id': cls.unit.id,
            'standard_price': 60, 'list_price': 100, 'taxes_id': [(5,)]})

    def _sale(self, qty=10, price=100, confirm=True, currency=None, **line):
        vals = {'partner_id': self.partner.id, 'company_id': self.company.id}
        if currency:
            vals['pricelist_id'] = self.env['product.pricelist'].create({
                'name': 'Devise', 'currency_id': currency.id}).id
        order = self.env['sale.order'].create({**vals, 'order_line': [(0, 0, {
            'product_id': self.product.id, 'product_uom_qty': qty,
            'price_unit': price, 'tax_ids': [(5,)], **line})]})
        if confirm:
            order.action_confirm()
        return order

    def _ticket(self, qty=5, price=80, **line):
        config = self.env['pos.config'].search(
            [('company_id', '=', self.company.id)], limit=1)
        if not config:
            journal = self.env['account.journal'].create({
                'name': 'Caisse', 'code': 'PCAIS', 'type': 'general',
                'company_id': self.company.id})
            config = self.env['pos.config'].create({
                'name': 'Caisse', 'company_id': self.company.id,
                'journal_id': journal.id, 'invoice_journal_id': False,
                'payment_method_ids': [(5,)]})
            self.env['pos.session'].create({
                'config_id': config.id, 'user_id': self.env.uid})
        session = self.env['pos.session'].search(
            [('config_id', '=', config.id)], limit=1)
        total = qty * price
        return self.env['pos.order'].create({
            'session_id': session.id, 'company_id': self.company.id,
            'state': 'paid', 'amount_tax': 0, 'amount_total': total,
            'amount_paid': total, 'amount_return': 0,
            'lines': [(0, 0, {
                'product_id': self.product.id, 'qty': qty, 'price_unit': price,
                'price_subtotal': total, 'price_subtotal_incl': total,
                **line})]})

    def _run(self, source=None):
        records = self.env['marge.analysis'].run_analysis(
            self.company, self.today - timedelta(days=30), self.today, source)
        return records.filtered(lambda r: r.product_id == self.product)

    def test_auto_without_pos_uses_sales(self):
        self._sale()
        row = self._run()
        self.assertEqual(row.source, 'sale')
        self.assertEqual((row.qty_sold, row.revenue_ht), (10, 1000))
        self.assertAlmostEqual(row.margin_total, 400)
        self.assertAlmostEqual(row.markup_rate, 40)

    def test_auto_with_pos_keeps_tickets(self):
        self._sale()
        self._ticket()
        row = self._run()
        self.assertEqual(row.source, 'pos')
        self.assertEqual((row.qty_sold, row.revenue_ht), (5, 400))

    def test_both_are_added(self):
        self._sale()
        self._ticket()
        row = self._run('both')
        self.assertEqual((row.qty_sold, row.revenue_ht), (15, 1400))
        self.assertAlmostEqual(row.margin_total, 1400 - 15 * 60)

    def test_both_counts_order_paid_at_pos_once(self):
        if 'sale_order_line_id' not in self.env['pos.order.line']._fields:
            self.skipTest("pos_sale absent")
        order = self._sale()
        self._ticket(qty=10, price=100, sale_order_line_id=order.order_line.id)
        self.assertEqual(self._run('both').qty_sold, 10)
        self.assertEqual(self._run('pos').qty_sold, 10)

    def test_carton_and_discount(self):
        self._sale(qty=2, price=1200, product_uom_id=self.carton.id, discount=10)
        row = self._run('sale')
        self.assertAlmostEqual(row.qty_sold, 24)
        self.assertAlmostEqual(row.revenue_ht, 2160)
        self.assertAlmostEqual(row.price_real_ht, 90)

    def test_foreign_currency(self):
        currency = self.env['res.currency'].create({
            'name': 'TDV', 'symbol': 'T', 'rounding': 0.01})
        self.env['res.currency.rate'].create({
            'name': self.today - timedelta(days=60), 'rate': 0.5,
            'currency_id': currency.id, 'company_id': self.company.id})
        order = self._sale(price=50, currency=currency)
        self.assertEqual(order.currency_id, currency)
        self.assertAlmostEqual(self._run('sale').revenue_ht, 1000)

    def test_quotation_and_cancelled_ignored(self):
        self._sale(confirm=False)
        self._sale()._action_cancel()
        self.assertFalse(self._run('sale'))

    def test_company_setting_and_wizard(self):
        self._sale()
        self._ticket()
        self.company.marge_source = 'sale'
        self.assertEqual(self._run().source, 'sale')
        wizard = Form(self.env['marge.compute.wizard']).save()
        self.assertEqual(wizard.source, 'sale')
        for source, qty in (('pos', 5), ('sale', 10), ('both', 15), ('auto', 5)):
            with self.subTest(source=source):
                with Form(self.env['marge.compute.wizard']) as form:
                    form.source = source
                form.record.action_compute()
                self.assertEqual(self.env['marge.analysis'].search([
                    ('product_id', '=', self.product.id)]).qty_sold, qty)

    def test_menu_is_under_sales_only(self):
        root = self.env.ref('marge_produits.menu_marge_root')
        self.assertEqual(root.parent_id, self.env.ref('sale.sale_menu_root'))
        self.assertFalse(self.env['ir.ui.menu'].search([
            ('id', 'child_of', self.env.ref('point_of_sale.menu_point_root').id),
            ('name', '=', root.name)]))

    def test_settings_reachable_without_pos(self):
        """Les seuils se reglent meme si aucune caisse n'existe."""
        settings = Form(self.env['res.config.settings'])
        settings.marge_source = 'both'
        settings.save().execute()
        self.assertEqual(self.company.marge_source, 'both')
