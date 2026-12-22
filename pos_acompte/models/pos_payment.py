# -*- coding: utf-8 -*-
"""Imputation d'un acompte sur un paiement de vente.

La caisse transmet la RÉFÉRENCE de l'acompte (`acompte_name`) plutôt qu'une
relation : les modèles chargés côté POS ne connaissent pas `pos.acompte`, et une
relation non chargée casserait la synchronisation des commandes. Le serveur
résout la référence, contrôle le solde (le contrôle de l'interface ne suffit
pas) et enregistre l'imputation.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class PosPayment(models.Model):
    _inherit = 'pos.payment'

    acompte_name = fields.Char(
        string="Référence de l'acompte", copy=False,
        help="Référence de l'acompte imputé, transmise par la caisse.")
    acompte_id = fields.Many2one('pos.acompte', string="Acompte imputé",
                                 readonly=True, copy=False)

    @api.model
    def _load_pos_data_fields(self, config_id):
        fields_list = super()._load_pos_data_fields(config_id)
        # Une liste vide signifie « tous les champs » : ne pas la transformer
        # en liste restrictive (cf. sopai_pos/models/pos_order.py).
        if fields_list and 'acompte_name' not in fields_list:
            fields_list.append('acompte_name')
        return fields_list

    @api.model_create_multi
    def create(self, vals_list):
        payments = super().create(vals_list)
        for payment in payments:
            if payment.payment_method_id.is_acompte:
                payment._apply_acompte()
        return payments

    def unlink(self):
        """Supprimer le paiement rend son solde à l'acompte.

        `pos.acompte.usage.payment_id` porte un ``ondelete='cascade'`` : sans ce
        passage par l'ORM, PostgreSQL efface l'imputation en SQL et Odoo ne
        recalcule jamais `amount_used` de l'acompte. Voir `pos_order.py` pour le
        detail du symptome."""
        self.env['pos.acompte.usage'].sudo().search(
            [('payment_id', 'in', self.ids)]).unlink()
        return super().unlink()

    def _apply_acompte(self):
        """Contrôle et enregistre l'imputation. Un montant négatif (avoir sur
        une vente déjà réglée par acompte) recrédite le solde."""
        self.ensure_one()
        acompte = self.acompte_id
        if not acompte and self.acompte_name:
            acompte = self.env['pos.acompte'].search([
                ('name', '=', self.acompte_name),
                ('company_id', '=', self.company_id.id)], limit=1)
        if not acompte:
            raise UserError(_(
                "Paiement par acompte sans acompte identifié : sélectionnez "
                "l'acompte du client sur l'écran de paiement."))
        partner = self.pos_order_id.partner_id
        if partner and acompte.partner_id != partner:
            raise UserError(_(
                "L'acompte %(a)s appartient à %(c)s : il ne peut pas régler la "
                "commande de %(o)s.", a=acompte.name,
                c=acompte.partner_id.display_name, o=partner.display_name))
        if not partner:
            raise UserError(_(
                "Sélectionnez le client sur la commande avant d'imputer son "
                "acompte."))
        rounding = acompte.currency_id.rounding or 0.01
        if self.amount > 0 and self.amount > acompte.amount_residual + rounding / 2.0:
            raise UserError(_(
                "L'acompte %(a)s n'a que %(r)s de solde disponible : "
                "impossible d'imputer %(m)s.", a=acompte.name,
                r=acompte.amount_residual, m=self.amount))
        if self.amount < 0 and -self.amount > acompte.amount_used + rounding / 2.0:
            raise UserError(_(
                "L'acompte %(a)s n'a que %(u)s d'imputations à annuler.",
                a=acompte.name, u=acompte.amount_used))
        self.env['pos.acompte.usage'].create({
            'acompte_id': acompte.id,
            'payment_id': self.id,
            'order_id': self.pos_order_id.id,
            'amount': self.amount,
        })
        self.write({'acompte_id': acompte.id, 'acompte_name': acompte.name})
        # Retrait de la commande : la vente est FACTURÉE. L'avance est alors
        # soldée par le compte client à la clôture de session
        # (Débit 419100 / Crédit 411) au lieu d'être imputée directement sur
        # les comptes de produits. Garde-fou serveur : l'interface pose déjà
        # le drapeau, mais elle n'est pas une garantie.
        if self.amount > 0 and not self.pos_order_id.to_invoice:
            self.pos_order_id.to_invoice = True
        acompte.message_post(body=_(
            "Imputé sur la vente %(o)s : %(m)s (solde restant %(r)s).",
            o=self.pos_order_id.name or '', m=self.amount,
            r=acompte.amount_residual))
