# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

# Motifs qui ne s'expliquent pas d'eux-mêmes : l'achat aurait pu, en
# principe, être préparé et approuvé à l'avance par commande fournisseur.
REASONS_TO_JUSTIFY = ('urgence', 'indisponibilite', 'autre')


class AvanceAchat(models.Model):
    _inherit = 'avance.achat'

    circuit_enabled = fields.Boolean(
        related='company_id.circuit_achat_enabled')
    circuit_po_product_names = fields.Char(
        string="Articles habituellement commandés",
        compute='_compute_circuit_po_product_names',
        help="Articles de la demande pour lesquels un fournisseur est "
             "référencé : ils s'achètent normalement par commande "
             "fournisseur, après contrôle et approbation.")

    @api.depends('line_ids.product_id', 'company_id')
    def _compute_circuit_po_product_names(self):
        for avance in self:
            company = avance.company_id
            products = avance.line_ids.product_id.filtered(
                lambda p: p.seller_ids.filtered(
                    lambda s: not s.company_id or s.company_id == company))
            avance.circuit_po_product_names = ", ".join(
                products.mapped('display_name'))

    def action_confirm(self):
        for avance in self.filtered('circuit_enabled'):
            if avance.reason in REASONS_TO_JUSTIFY \
                    and not (avance.reason_note or '').strip():
                raise UserError(_(
                    "Demande %s : précisez pourquoi cet achat n'a pas pu "
                    "être préparé par commande fournisseur (champ « Précisions "
                    "sur le motif »).", avance.name))
        res = super().action_confirm()
        for avance in self.filtered(
                lambda a: a.circuit_enabled and a.state == 'to_approve'
                and a.reason != 'denree_fraiche'
                and a.circuit_po_product_names):
            avance.message_post(body=_(
                "Articles habituellement achetés par commande fournisseur : "
                "%s.", avance.circuit_po_product_names))
        return res

    def action_make_decision(self, decision):
        """Les étapes se franchissent dans l'ordre : l'approbation ne peut
        pas précéder le contrôle prévu par le circuit."""
        user = self.env.user
        for avance in self.filtered('circuit_enabled'):
            stage = avance.current_approval_stage_id
            if stage and user not in stage.user_ids:
                raise UserError(_(
                    "La demande %(name)s attend d'abord la décision de "
                    "l'étape « %(stage)s » (%(users)s).",
                    name=avance.name, stage=stage.name,
                    users=", ".join(stage.user_ids.mapped('name'))))
            if user == avance.requester_id \
                    and not user.has_group('avance_achat.group_avance_admin'):
                raise UserError(_(
                    "Vous avez demandé l'achat direct %s : vous ne pouvez "
                    "pas en décider.", avance.name))
        return super().action_make_decision(decision)
