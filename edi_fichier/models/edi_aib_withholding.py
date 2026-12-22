# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class EdiAibWithholding(models.Model):
    """Une retenue à la source (AIB, TVATE, PRNR, RIRF) effectivement
    appliquée au règlement d'une facture : opérée par nous sur un
    fournisseur (achat) ou subie de la part d'un client (vente).

    Une facture peut porter plusieurs retenues : une par paiement
    (paiement partiel = retenue au prorata), ou une OD manuelle. La
    somme des retenues est comparée à l'AIB total de la facture pour
    connaître l'AIB restant à prélever. Chaque retenue est déclarée
    dans l'annexe EDI AIB du mois de sa date.
    """
    _name = 'edi.aib.withholding'
    _description = "Retenue à la source au paiement"
    _order = 'date desc, id desc'

    move_id = fields.Many2one(
        'account.move', string="Facture", required=True,
        ondelete='cascade', index=True,
        domain="[('move_type', 'in', ('in_invoice', 'in_refund', 'out_invoice', 'out_refund'))]")
    direction = fields.Selection(
        selection=[('purchase', "Retenue opérée (achat)"),
                   ('sale', "Retenue subie (vente)")],
        string="Sens", compute='_compute_direction', store=True)
    company_id = fields.Many2one(
        related='move_id.company_id', store=True)
    currency_id = fields.Many2one(related='move_id.currency_id')
    partner_id = fields.Many2one(
        related='move_id.partner_id', store=True, string="Tiers")
    tax_id = fields.Many2one(
        'account.tax', string="Taxe retenue", required=True,
        ondelete='restrict')
    date = fields.Date(
        string="Date de la retenue", required=True, index=True,
        help="Date du paiement (ou de l'OD). Détermine le mois de la "
             "déclaration EDI (annexe de la catégorie de la taxe) dans "
             "laquelle la retenue est reportée.")
    paid_amount = fields.Monetary(
        string="Part de facture réglée", currency_field='currency_id',
        help="Montant TTC de la facture apuré par ce règlement, avant "
             "déduction de la retenue.")
    base_amount = fields.Monetary(
        string="Base HT retenue", currency_field='currency_id',
        help="Part du montant HT de la facture sur laquelle porte cette "
             "retenue (au prorata du règlement).")
    amount = fields.Monetary(
        string="Montant retenu", currency_field='currency_id',
        required=True)
    entry_move_id = fields.Many2one(
        'account.move', string="Écriture comptable", ondelete='set null',
        help="Mouvement du paiement (retenue intégrée au paiement) ou "
             "OD de retenue.")
    payment_id = fields.Many2one(
        'account.payment', string="Paiement", ondelete='set null')
    origin = fields.Selection(
        selection=[
            ('payment', "Paiement"),
            ('manual', "OD manuelle"),
            ('legacy', "Reprise"),
        ],
        string="Origine", default='payment', required=True)

    @api.depends('move_id.move_type')
    def _compute_direction(self):
        for rec in self:
            rec.direction = 'sale' if rec.move_id.move_type in (
                'out_invoice', 'out_refund') else 'purchase'

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @api.model
    def _entry_payment(self, entry):
        """Paiement à l'origine d'une écriture (nom du champ différent
        selon la version d'Odoo)."""
        for fname in ('origin_payment_id', 'payment_id'):
            if fname in entry._fields and entry[fname]:
                return entry[fname]
        return self.env['account.payment']

    def action_open_entry(self):
        self.ensure_one()
        if not self.entry_move_id:
            raise UserError(_("Aucune écriture n'est rattachée à cette retenue."))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.entry_move_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_cancel(self):
        """Annule la retenue.

        - Retenue intégrée à un paiement : le paiement est annulé (ce
          qui annule à la fois le décaissement et la retenue) ; la part
          de facture correspondante redevient à régler.
        - OD manuelle : l'OD est contre-passée.
        La ligne de retenue est ensuite supprimée, ce qui remet à jour
        l'AIB restant à prélever de la facture.
        """
        today = fields.Date.context_today(self)
        for rec in self:
            entry = rec.entry_move_id
            if entry and entry.state == 'posted':
                payment = rec.payment_id or self._entry_payment(entry)
                if payment:
                    if payment.state != 'draft':
                        payment.action_draft()
                    payment.action_cancel()
                else:
                    reversal = entry._reverse_moves(
                        default_values_list=[{
                            'date': today,
                            'ref': _("Annulation de la retenue %s") % entry.name,
                        }],
                        cancel=True,
                    )
                    if reversal and reversal.state != 'posted':
                        reversal.action_post()
        moves = self.move_id
        self.unlink()
        moves.invalidate_recordset()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Retenue annulée"),
                'message': _(
                    "La retenue a été annulée. Si elle faisait partie "
                    "d'un paiement, ce paiement a aussi été annulé : la "
                    "part correspondante de la facture redevient à régler."),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
