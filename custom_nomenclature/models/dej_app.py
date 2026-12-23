# -*- coding: utf-8 -*-
# customs_declaration_extended/models/purchase_order_line.py

from odoo import models, fields, api
import math


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    # ===================================================================
    # NOUVEAUX CHAMPS : traçabilité de la déclaration dédiée
    # ===================================================================
    has_customs_declaration_line = fields.Boolean(
        string="Déclaration douanière par ligne créée",
        readonly=True,
        copy=False,
        help="Si coché, cette ligne a déjà sa propre déclaration douanière → elle est exclue des déclarations complètes"
    )

    customs_declaration_line_id = fields.Many2one(
        'customs.declaration',
        string="Dernière déclaration dédiée",
        readonly=True,
        copy=False,
        domain="[('declaration_type', '=', 'line')]"
    )

    customs_declaration_line_ids = fields.One2many(
        'customs.declaration',
        'origin_purchase_line_id',
        string="Historique des déclarations dédiées",
        domain="[('declaration_type', '=', 'line')]"
    )

    # ===================================================================
    # Surcharge du bouton "Coût" → on marque la ligne comme traitée
    # ===================================================================
    def action_create_declaration_from_line(self, transport_mode=None):
        """Surcharge propre du bouton calculator"""
        self.ensure_one()

        # Si le mode n'est pas passé, on tente de le récupérer du contexte (décl. globale)
        if not transport_mode and self.env.context.get('active_model') == 'customs.declaration':
            active_id = self.env.context.get('active_id')
            if active_id:
                parent_decl = self.env['customs.declaration'].browse(active_id)
                transport_mode = parent_decl.transport_mode

        # Création de la déclaration par ligne avec le bon mode de transport
        declaration = self.env['customs.declaration'].create({
            'declaration_type': 'line',
            'transport_mode': transport_mode or 'maritime',
            'origin_purchase_line_id': self.id,
            'purchase_order_ids': [(6, 0, [self.order_id.id])],
            'name': 'Nouveau',
        })

        # MARQUAGE DE LA LIGNE → elle ne réapparaîtra plus dans les déclarations complètes
        self.write({
            'has_customs_declaration_line': True,
            'customs_declaration_line_id': declaration.id,
        })

        # Message dans le chatter du bon de commande
        self.order_id.message_post(
            body=f"Déclaration douanière par ligne créée pour <strong>{self.product_id.display_name}</strong> → "
                 f"<a href='#' data-oe-model='customs.declaration' data-oe-id='{declaration.id}'>{declaration.name or 'Brouillon'}</a>"
        )

        return declaration.get_formview_action()


# -*- coding: utf-8 -*-
# customs_declaration_extended/models/customs_declaration.py

from odoo import models, api


class CustomsDeclaration(models.Model):
    _inherit = 'customs.declaration'

    @api.depends('purchase_order_ids', 'origin_purchase_line_id', 'declaration_type')
    def _compute_purchase_lines(self):
        """On exclut automatiquement les lignes qui ont déjà une déclaration dédiée"""
        for rec in self:
            if rec.declaration_type == 'line' and rec.origin_purchase_line_id:
                rec.purchase_line_ids = rec.origin_purchase_line_id
            else:
                lines = self.env['purchase.order.line']
                for po in rec.purchase_order_ids:
                    for line in po.order_line:
                        # ON NE FILTRE PLUS PAR has_customs_declaration_line
                        lines |= line
                rec.purchase_line_ids = lines.sorted('sequence')

    def action_create_all_line_declarations(self):
        """Crée une déclaration dédiée pour chaque ligne de produit non encore traitée"""
        self.ensure_one()
        count = 0
        lines_to_process = self.purchase_line_ids
        for line in lines_to_process:
            line.action_create_declaration_from_line(transport_mode=self.transport_mode)
            count += 1
        
        if count > 0:
            self.message_post(body=f"Traitement groupé : {count} déclarations dédiées créées.")
        return True