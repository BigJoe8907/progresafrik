# -*- coding: utf-8 -*-
# models/purchase_order_line.py

from odoo import models, fields, api


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    # ===================================================================
    # CHAMPS CALCULÉS – Affichés dans la déclaration douanière
    # ===================================================================

    customs_approx_cost = fields.Float(
        string="Coût total AML-BCG",
        compute='_compute_customs_costs',
        readonly=True,
        help="Part du coût total AML-BCG affectée à cette ligne (prorata CIF)",
        digits=(16, 2)
    )

    customs_approx_unit_cost = fields.Float(
        string="Coût unitaire (AML-BCG)",
        compute='_compute_customs_costs',
        readonly=True,
        help="Total AML-BCG divisé par la quantité de cette ligne",
        digits=(16, 2)
    )

    customs_approx_unit_cost_rounded = fields.Float(
        string="Coût unitaire réel (sans arrondi)",
        compute='_compute_customs_costs',
        readonly=True,
        help="Coût unitaire avec précision décimale complète",
        digits=(16, 2)
    )

    # ===================================================================
    # COMPUTE – NOUVEAU CALCUL SIMPLE : Total AML-BCG ÷ Qté
    # ===================================================================

    @api.depends_context('active_id', 'active_model')
    def _compute_customs_costs(self):
        for line in self:
            # Valeurs par défaut
            line.customs_approx_cost = 0.0
            line.customs_approx_unit_cost = 0.0
            line.customs_approx_unit_cost_rounded = 0.0

            # On ne calcule que dans une déclaration douanière
            if self.env.context.get('active_model') != 'customs.declaration':
                continue

            active_id = self.env.context.get('active_id')
            if not active_id:
                continue

            declaration = self.env['customs.declaration'].browse(active_id)
            if not declaration.exists() or declaration.total_amlbcg <= 0:
                continue

            # CALCUL AU PRORATA (basé sur la valeur CIF)
            total_cif = declaration.cif_value or 1.0
            company_currency = self.env.company.currency_id
            date = declaration.declaration_date or fields.Date.context_today(self)
            
            # Valeur CIF de cette ligne convertie en FCFA
            line_cif = line.currency_id._convert(
                line.price_subtotal, company_currency, self.env.company, date
            )
            
            # Part du coût logistique (hors TVA/AIB) pour cette ligne
            line_logistic_share = (line_cif / total_cif) * declaration.logistic_cost_approx
            
            qty = line.product_qty or 1.0
            # Nouveau coût unitaire = (Part Logistique + Valeur CIF de la ligne) / Quantité
            unit_cost = (line_logistic_share + line_cif) / qty
            unit_cost_rounded = unit_cost

            line.customs_approx_cost = line_logistic_share + line_cif
            line.customs_approx_unit_cost = unit_cost
            line.customs_approx_unit_cost_rounded = unit_cost_rounded

    # ===================================================================
    # BOUTON "Coût" → Créer une déclaration par ligne
    # ===================================================================

    def action_create_declaration_from_line(self):
        """Crée une déclaration douanière dédiée à cette ligne uniquement"""
        self.ensure_one()
        declaration = self.env['customs.declaration'].create({
            'declaration_type': 'line',
            'origin_purchase_line_id': self.id,
            'purchase_order_ids': [(6, 0, [self.order_id.id])],
            'name': 'Nouveau',
        })
        return declaration.get_formview_action()