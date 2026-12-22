# -*- coding: utf-8 -*-
from odoo import fields, models, tools


class AvanceAchatReport(models.Model):
    _name = 'avance.achat.report'
    _description = "Analyse des demandes d'achat direct"
    _auto = False
    _order = 'request_date desc'

    avance_id = fields.Many2one('avance.achat', string="Demande",
                                readonly=True)
    name = fields.Char(string="Reference", readonly=True)
    state = fields.Selection([
        ('draft', "Brouillon"),
        ('to_approve', "A autoriser"),
        ('approved', "A receptionner"),
        ('received', "Receptionnee"),
        ('closed', "Cloturee"),
        ('refused', "Refusee"),
        ('cancelled', "Annulee"),
    ], string="Etat", readonly=True)
    requester_id = fields.Many2one('res.users', string="Demandeur",
                                   readonly=True)
    warehouse_id = fields.Many2one('stock.warehouse', string="Entrepot",
                                   readonly=True)
    destination_partner_id = fields.Many2one(
        'res.partner', string="Destination", readonly=True)
    nature_id = fields.Many2one('avance.achat.nature', string="Nature",
                                readonly=True)
    reason = fields.Char(string="Motif", readonly=True)
    request_date = fields.Date(string="Date de demande", readonly=True)
    product_id = fields.Many2one('product.product', string="Article",
                                 readonly=True)
    line_name = fields.Char(string="Designation", readonly=True)
    partner_id = fields.Many2one('res.partner', string="Fournisseur",
                                 readonly=True)
    quantity = fields.Float(string="Quantite confirmee", readonly=True)
    qty_received = fields.Float(string="Recu", readonly=True)
    qty_invoiced = fields.Float(string="Facture", readonly=True)
    price_unit = fields.Float(string="Prix unitaire", readonly=True)
    amount_line = fields.Float(string="Montant de la ligne", readonly=True)
    amount_invoiced = fields.Float(string="Montant facture", readonly=True)
    is_pending = fields.Boolean(string="En attente de reception",
                                readonly=True)
    company_id = fields.Many2one('res.company', string="Societe",
                                 readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW %s AS (
                SELECT
                    l.id                        AS id,
                    a.id                        AS avance_id,
                    a.name                      AS name,
                    a.state                     AS state,
                    a.requester_id              AS requester_id,
                    a.warehouse_id              AS warehouse_id,
                    a.destination_partner_id    AS destination_partner_id,
                    a.nature_id                 AS nature_id,
                    a.reason                    AS reason,
                    a.request_date              AS request_date,
                    l.product_id                AS product_id,
                    l.name                      AS line_name,
                    l.partner_id                AS partner_id,
                    l.quantity                  AS quantity,
                    l.qty_received              AS qty_received,
                    l.qty_invoiced              AS qty_invoiced,
                    l.price_unit                AS price_unit,
                    l.price_subtotal            AS amount_line,
                    l.amount_invoiced           AS amount_invoiced,
                    (a.state = 'approved')      AS is_pending,
                    a.company_id                AS company_id
                FROM avance_achat_line l
                JOIN avance_achat a ON a.id = l.avance_id
            )
        """ % self._table)
