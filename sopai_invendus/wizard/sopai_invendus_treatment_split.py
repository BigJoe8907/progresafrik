# -*- coding: utf-8 -*-
"""Fractionner un invendu entre plusieurs actions.

La quantité détachée est RETIRÉE de la ligne d'origine et affectée à une
nouvelle ligne (ou ajoutée à la ligne existante de même action/cause) : le
total affecté reste toujours égal à l'invendu compté. Répéter l'opération
permet de répartir un produit sur trois ou quatre actions.
"""
from odoo import _, fields, models
from odoo.exceptions import UserError

from ..models.product_template import INVENDUS_ACTIONS
from ..models.sopai_invendus_account import CAUSES


class SopaiInvendusTreatmentLineSplit(models.TransientModel):
    _name = 'sopai.invendus.treatment.line.split'
    _description = "Fractionner un invendu entre plusieurs actions"

    line_id = fields.Many2one('sopai.invendus.treatment.line', required=True,
                              ondelete='cascade')
    product_id = fields.Many2one(related='line_id.product_id', readonly=True)
    product_uom_id = fields.Many2one(related='line_id.product_uom_id',
                                     readonly=True)
    qty_counted = fields.Float(related='line_id.qty_counted', readonly=True)
    quantity_source = fields.Float(string="Quantité de la ligne",
                                   related='line_id.quantity', readonly=True)
    source_action = fields.Selection(related='line_id.action', readonly=True,
                                     string="Action de la ligne")
    quantity = fields.Float(string="Quantité à détacher", required=True)
    action = fields.Selection(INVENDUS_ACTIONS, string="Nouvelle action",
                              required=True)
    cause = fields.Selection(CAUSES, string="Cause")

    def action_apply(self):
        self.ensure_one()
        line = self.line_id
        if line.treatment_id.state != 'draft':
            raise UserError(_("Seul un traitement en brouillon peut être "
                              "fractionné."))
        if self.quantity <= 0:
            raise UserError(_("La quantité à détacher doit être positive."))
        if self.quantity >= line.quantity:
            raise UserError(_(
                "La quantité à détacher (%(q)s) doit être inférieure à la "
                "quantité de la ligne (%(s)s). Pour affecter la totalité à une "
                "autre action, changez simplement l'action de la ligne.",
                q=self.quantity, s=line.quantity))
        if self.action == line.action and self.cause == line.cause:
            raise UserError(_("Choisissez une action (ou une cause) différente "
                              "de celle de la ligne d'origine."))
        # Même action ET même cause déjà présentes sur une autre ligne du
        # produit : on regroupe plutôt que de multiplier les lignes.
        twin = line.treatment_id.line_ids.filtered(
            lambda l: l.id != line.id and l.product_id == line.product_id
            and l.action == self.action and l.cause == self.cause)
        if twin:
            twin[0].quantity += self.quantity
        else:
            self.env['sopai.invendus.treatment.line'].create({
                'treatment_id': line.treatment_id.id,
                'sequence': line.sequence,
                'product_id': line.product_id.id,
                'quantity': self.quantity,
                'action': self.action,
                'cause': self.cause,
            })
        line.quantity -= self.quantity
        return {'type': 'ir.actions.act_window_close'}
