# -*- coding: utf-8 -*-
from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSupplierPrice(TransactionCase):
    """Le prix d'achat retenu est dans l'unite de l'article et la devise de
    la societe, quelle que soit la facon dont le fournisseur cote."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.currency = cls.company.currency_id
        cls.foreign = cls.env['res.currency'].create({
            'name': 'TDV', 'symbol': 'T', 'rounding': 0.01})
        # 1 devise etrangere = 600 unites de la monnaie de la societe.
        cls.env['res.currency.rate'].create({
            'name': fields.Date.today(), 'currency_id': cls.foreign.id,
            'company_id': cls.company.id, 'rate': 1 / 600})
        cls.pair = cls.env['uom.uom'].create({
            'name': 'Paire test', 'relative_factor': 1.0,
            'relative_uom_id': cls.env.ref('uom.product_uom_unit').id})
        cls.carton = cls.env['uom.uom'].create({
            'name': 'Carton de 120 paires test', 'relative_factor': 120.0,
            'relative_uom_id': cls.pair.id})
        cls.partner = cls.env['res.partner'].create({'name': 'Fournisseur'})
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.company.id)], limit=1)

    def _product(self, **seller):
        return self.env['product.product'].create({
            'name': 'Article', 'is_storable': True, 'uom_id': self.pair.id,
            'seller_ids': [(0, 0, {
                'partner_id': self.partner.id, 'product_uom_id': self.pair.id,
                'currency_id': self.currency.id, **seller})],
        })

    def _info(self, product):
        return self.env['reappro.analysis']._supplier_info(
            product, self.company)[product.id]

    def _order_line(self, product):
        line = self.env['reappro.analysis'].create({
            'product_id': product.id, 'company_id': self.company.id,
            'warehouse_id': self.warehouse.id, 'target_qty': 240,
            'consumption': 10, 'lead_days_used': 3,
            'seller_id': self.partner.id,
            'seller_price': self._info(product)['price']})
        line.action_create_purchase_orders()
        return self.env['purchase.order.line'].search(
            [('product_id', '=', product.id)])

    def test_same_unit_and_currency(self):
        self.assertAlmostEqual(self._info(self._product(price=3500))['price'], 3500)

    def test_carton(self):
        info = self._info(self._product(
            price=216000, min_qty=2, product_uom_id=self.carton.id))
        self.assertAlmostEqual(info['price'], 1800)
        self.assertAlmostEqual(info['min_qty'], 240)

    def test_foreign_currency(self):
        info = self._info(self._product(price=18, currency_id=self.foreign.id))
        self.assertAlmostEqual(info['price'], 10800, places=2)

    def test_purchase_order_carton_with_discount(self):
        """La remise est appliquee une fois, et une seule."""
        line = self._order_line(self._product(
            price=216000, discount=10, product_uom_id=self.carton.id))
        self.assertEqual(line.product_uom_id, self.pair)
        self.assertAlmostEqual(line.price_subtotal, 240 * 1620, places=2)

    def test_purchase_order_in_supplier_currency(self):
        self.partner.with_company(
            self.company).property_purchase_currency_id = self.foreign
        line = self._order_line(self._product(
            price=18, currency_id=self.foreign.id))
        self.assertEqual(line.currency_id, self.foreign)
        self.assertAlmostEqual(line.price_unit, 18, places=2)
