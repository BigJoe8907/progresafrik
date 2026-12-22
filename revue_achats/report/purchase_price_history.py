# -*- coding: utf-8 -*-
from odoo import fields, models, tools


class PurchasePriceHistory(models.Model):
    """Historique unifie des prix d'achat.

    Deux sources, sans double compte : les lignes de bons de commande
    confirmes, et les lignes de factures fournisseurs qui ne sont rattachees
    a aucun bon de commande (saisie directe, achats de marche justifies par
    une avance).
    """
    _name = 'purchase.price.history'
    _description = "Historique des prix d'achat"
    _auto = False
    _order = 'date desc, id desc'

    source = fields.Selection([
        ('order', "Bon de commande"),
        ('bill', "Facture directe"),
    ], string="Origine", readonly=True)
    date = fields.Date(string="Date", readonly=True)
    product_id = fields.Many2one('product.product', string="Article",
                                 readonly=True)
    product_tmpl_id = fields.Many2one('product.template', string="Modele",
                                      readonly=True)
    categ_id = fields.Many2one('product.category', string="Categorie",
                               readonly=True)
    partner_id = fields.Many2one('res.partner', string="Fournisseur",
                                 readonly=True)
    quantity = fields.Float(string="Quantite", readonly=True)
    price_unit = fields.Float(string="Prix unitaire", readonly=True)
    amount_total = fields.Float(string="Montant", readonly=True)
    reference = fields.Char(string="Piece", readonly=True)
    currency_id = fields.Many2one('res.currency', string="Devise",
                                  readonly=True)
    company_id = fields.Many2one('res.company', string="Societe",
                                 readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW %s AS (
                SELECT
                    pol.id                          AS id,
                    'order'                         AS source,
                    COALESCE(po.date_approve::date, po.date_order::date) AS date,
                    pol.product_id                  AS product_id,
                    pp.product_tmpl_id              AS product_tmpl_id,
                    pt.categ_id                     AS categ_id,
                    rp.commercial_partner_id        AS partner_id,
                    pol.product_qty                 AS quantity,
                    pol.price_unit                  AS price_unit,
                    pol.price_subtotal              AS amount_total,
                    po.name                         AS reference,
                    po.currency_id                  AS currency_id,
                    po.company_id                   AS company_id
                FROM purchase_order_line pol
                JOIN purchase_order po ON po.id = pol.order_id
                JOIN product_product pp ON pp.id = pol.product_id
                JOIN product_template pt ON pt.id = pp.product_tmpl_id
                JOIN res_partner rp ON rp.id = po.partner_id
                WHERE po.state IN ('purchase', 'done')
                  AND pol.product_id IS NOT NULL
                  AND pol.product_qty > 0

                UNION ALL

                SELECT
                    2000000000 + aml.id             AS id,
                    'bill'                          AS source,
                    COALESCE(am.invoice_date, am.date) AS date,
                    aml.product_id                  AS product_id,
                    pp.product_tmpl_id              AS product_tmpl_id,
                    pt.categ_id                     AS categ_id,
                    rp.commercial_partner_id        AS partner_id,
                    aml.quantity                    AS quantity,
                    aml.price_unit                  AS price_unit,
                    aml.price_subtotal              AS amount_total,
                    am.name                         AS reference,
                    am.currency_id                  AS currency_id,
                    am.company_id                   AS company_id
                FROM account_move_line aml
                JOIN account_move am ON am.id = aml.move_id
                JOIN product_product pp ON pp.id = aml.product_id
                JOIN product_template pt ON pt.id = pp.product_tmpl_id
                JOIN res_partner rp ON rp.id = am.partner_id
                WHERE am.move_type = 'in_invoice'
                  AND am.state = 'posted'
                  AND aml.display_type = 'product'
                  AND aml.product_id IS NOT NULL
                  AND aml.quantity > 0
                  AND aml.purchase_line_id IS NULL
            )
        """ % self._table)
