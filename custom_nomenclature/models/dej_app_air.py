# customs_declaration_air_extended/models/purchase_order_line.py
# -*- coding: utf-8 -*-

from odoo import models, api, fields


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    # On ajoute un deuxième champ pour distinguer les deux types de déclarations
    has_customs_air_declaration_line = fields.Boolean(
        string="Déclaration aérienne par ligne créée",
        readonly=True,
        copy=False,
        help="Cette ligne a déjà une déclaration douanière aérienne dédiée"
    )

    customs_air_declaration_line_id = fields.Many2one(
        'customs.declaration.air',
        string="Déclaration aérienne dédiée",
        readonly=True,
        copy=False,
        domain="[('declaration_type', '=', 'line')]"
    )

    # Surcharge du bouton "Coût aérien" (l'avion)
    def action_create_air_declaration_from_line(self):
        self.ensure_one()

        declaration = self.env['customs.declaration.air'].create({
            'declaration_type': 'line',
            'origin_purchase_line_id': self.id,
            'purchase_order_ids': [(6, 0, [self.order_id.id])],
            'name': 'Nouveau',
        })

        # On marque la ligne comme déjà traitée en aérien
        self.write({
            'has_customs_air_declaration_line': True,
            'customs_air_declaration_line_id': declaration.id,
        })

        # Message dans le bon de commande
        self.order_id.message_post(
            body=f"Déclaration douanière <strong>aérienne</strong> par ligne créée pour {self.product_id.display_name} → "
                 f"<a href='#' data-oe-model='customs.declaration.air' data-oe-id='{declaration.id}'>"
                 f"{declaration.name or 'Brouillon'}</a>"
        )

        return declaration.get_formview_action()


# customs_declaration_air_extended/models/customs_declaration_air.py
# -*- coding: utf-8 -*-

from odoo import models, api


class CustomsDeclarationAir(models.Model):
    _inherit = 'customs.declaration.air'

    @api.depends('purchase_order_ids', 'origin_purchase_line_id', 'declaration_type')
    def _compute_purchase_lines(self):
        """Exclut les lignes qui ont déjà une déclaration aérienne dédiée"""
        for rec in self:
            if rec.declaration_type == 'line' and rec.origin_purchase_line_id:
                rec.purchase_line_ids = rec.origin_purchase_line_id
            else:
                lines = self.env['purchase.order.line']
                for po in rec.purchase_order_ids:
                    for line in po.order_line:
                        # On n'ajoute que les lignes SANS déclaration aérienne dédiée
                        if not line.has_customs_air_declaration_line:
                            lines |= line
                rec.purchase_line_ids = lines.sorted('sequence')

    def action_create_all_air_line_declarations(self):
        """Crée une déclaration dédiée pour chaque ligne de produit non encore traitée (Aérien)"""
        self.ensure_one()
        count = 0
        lines_to_process = self.purchase_line_ids.filtered(lambda l: not l.has_customs_air_declaration_line)
        for line in lines_to_process:
            line.action_create_air_declaration_from_line()
            count += 1
        
        if count > 0:
            self.message_post(body=f"Traitement groupé aérien : {count} déclarations dédiées créées.")
        return True