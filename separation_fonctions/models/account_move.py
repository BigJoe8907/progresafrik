# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = 'account.move'

    posted_by_id = fields.Many2one(
        'res.users',
        string="Comptabilise par",
        readonly=True,
        copy=False,
        tracking=True,
        help="Personne ayant comptabilise (poste) cette facture. Utilise "
             "pour la separation des fonctions Comptable / Payeur "
             "(procedure achats).",
    )

    # ------------------------------------------------------------------
    # Workflow « Soumettre pour paiement » (factures fournisseurs)
    # ------------------------------------------------------------------
    sf_payment_state = fields.Selection([
        ('none', "Non soumis"),
        ('submitted', "Soumis pour paiement"),
        ('first_approved', "Validé 1/2"),
        ('approved', "Approuvé pour paiement"),
    ], string="Circuit de paiement", default='none', copy=False,
        tracking=True,
        help="Le bouton « Payer » n'apparaît qu'une fois la demande "
             "approuvée par les deux validateurs.")
    sf_submitted_by_id = fields.Many2one(
        'res.users', string="Soumis par", readonly=True, copy=False)
    sf_approver1_id = fields.Many2one(
        'res.users', string="Validé par (1)", readonly=True, copy=False)
    sf_approver2_id = fields.Many2one(
        'res.users', string="Validé par (2)", readonly=True, copy=False)
    sf_enabled = fields.Boolean(
        related='company_id.sf_enabled',
        string="Séparation des fonctions active")
    sf_due_reached = fields.Boolean(
        compute='_compute_sf_flags', string="Échéance atteinte")
    sf_pay_locked = fields.Boolean(
        compute='_compute_sf_flags', string="Paiement verrouillé")
    sf_can_approve = fields.Boolean(
        compute='_compute_sf_can_approve', string="Peut valider")

    @api.depends('invoice_date_due', 'move_type', 'sf_payment_state',
                 'company_id.sf_enabled')
    def _compute_sf_flags(self):
        today = fields.Date.context_today(self)
        for move in self:
            move.sf_due_reached = bool(
                move.invoice_date_due and move.invoice_date_due <= today)
            move.sf_pay_locked = (
                move.company_id.sf_enabled
                and move.move_type == 'in_invoice'
                and move.sf_payment_state != 'approved')

    @api.depends('sf_payment_state', 'company_id.sf_enabled')
    @api.depends_context('uid')
    def _compute_sf_can_approve(self):
        uid = self.env.uid
        for move in self:
            company = move.company_id
            move.sf_can_approve = company.sf_enabled and (
                (move.sf_payment_state == 'submitted'
                 and company.sf_payment_validator1_id.id == uid)
                or (move.sf_payment_state == 'first_approved'
                    and company.sf_payment_validator2_id.id == uid))

    def action_sf_submit_payment(self):
        """Soumet la facture fournisseur pour paiement (à l'échéance)."""
        for move in self:
            if not move.company_id.sf_enabled:
                raise UserError(_(
                    "La séparation des fonctions n'est pas activée sur la "
                    "société %(c)s.", c=move.company_id.name))
            if move.move_type != 'in_invoice':
                raise UserError(_("Seule une facture fournisseur peut être "
                                  "soumise pour paiement."))
            if move.state != 'posted':
                raise UserError(_("Comptabilisez d'abord la facture."))
            if move.payment_state in ('paid', 'in_payment', 'reversed'):
                raise UserError(_("Cette facture est déjà payée."))
            if move.sf_payment_state != 'none':
                raise UserError(_("Cette facture est déjà dans le circuit "
                                  "de paiement."))
            today = fields.Date.context_today(move)
            if not move.invoice_date_due or move.invoice_date_due > today:
                raise UserError(_(
                    "La facture ne peut être soumise pour paiement qu'à "
                    "son échéance (%(d)s).",
                    d=move.invoice_date_due
                    and move.invoice_date_due.strftime('%d/%m/%Y') or '—'))
            v1 = move.company_id.sf_payment_validator1_id
            v2 = move.company_id.sf_payment_validator2_id
            if not v1 or not v2:
                raise UserError(_(
                    "Définissez les DEUX validateurs de paiement sur la "
                    "société (onglet « Séparation des fonctions »)."))
            move.write({'sf_payment_state': 'submitted',
                        'sf_submitted_by_id': self.env.uid})
            move.activity_schedule(
                'mail.mail_activity_data_todo', user_id=v1.id,
                summary=_("Valider le paiement de %s", move.name),
                note=_("Facture fournisseur soumise pour paiement : "
                       "validation 1/2 attendue."))
            move.message_post(body=_(
                "Facture soumise pour paiement par %(u)s. En attente de la "
                "validation de %(v)s (1/2).",
                u=self.env.user.name, v=v1.name))

    def action_sf_approve_payment(self):
        """Validation du paiement par les validateurs désignés (2 niveaux)."""
        for move in self:
            v1 = move.company_id.sf_payment_validator1_id
            v2 = move.company_id.sf_payment_validator2_id
            if move.sf_payment_state == 'submitted':
                if self.env.uid != v1.id:
                    raise UserError(_(
                        "Seul %(v)s (validateur 1) peut effectuer la "
                        "première validation.", v=v1.name or '—'))
                move.write({'sf_payment_state': 'first_approved',
                            'sf_approver1_id': self.env.uid})
                move.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=v2.id,
                    summary=_("Valider le paiement de %s", move.name),
                    note=_("Validation 2/2 attendue pour autoriser le "
                           "paiement."))
                move.message_post(body=_(
                    "Paiement validé 1/2 par %(u)s. En attente de la "
                    "validation de %(v)s (2/2).",
                    u=self.env.user.name, v=v2.name))
            elif move.sf_payment_state == 'first_approved':
                if self.env.uid != v2.id:
                    raise UserError(_(
                        "Seul %(v)s (validateur 2) peut effectuer la "
                        "seconde validation.", v=v2.name or '—'))
                move.write({'sf_payment_state': 'approved',
                            'sf_approver2_id': self.env.uid})
                submitter = move.sf_submitted_by_id
                move.message_post(
                    body=_(
                        "Paiement approuvé (2/2) par %(u)s : le règlement "
                        "peut maintenant être enregistré.",
                        u=self.env.user.name),
                    partner_ids=submitter.partner_id.ids)
                if submitter:
                    move.activity_schedule(
                        'mail.mail_activity_data_todo',
                        user_id=submitter.id,
                        summary=_("Paiement approuvé : %s", move.name),
                        note=_("Votre demande de paiement a été approuvée "
                               "par les deux validateurs. Vous pouvez "
                               "enregistrer le règlement."))
            else:
                raise UserError(_("Cette facture n'est pas en attente de "
                                  "validation."))

    def action_sf_refuse_payment(self):
        """Refus par un validateur : la demande repart de zéro."""
        for move in self:
            v_ids = (move.company_id.sf_payment_validator1_id.id,
                     move.company_id.sf_payment_validator2_id.id)
            if move.sf_payment_state not in ('submitted', 'first_approved'):
                raise UserError(_("Cette facture n'est pas en attente de "
                                  "validation."))
            if self.env.uid not in v_ids:
                raise UserError(_("Seuls les validateurs désignés peuvent "
                                  "refuser la demande."))
            submitter = move.sf_submitted_by_id
            move.write({'sf_payment_state': 'none',
                        'sf_submitted_by_id': False,
                        'sf_approver1_id': False,
                        'sf_approver2_id': False})
            move.message_post(
                body=_("Demande de paiement refusée par %(u)s.",
                       u=self.env.user.name),
                partner_ids=submitter.partner_id.ids)

    def action_register_payment(self):
        """Bloque l'enregistrement du paiement tant que la facture
        fournisseur n'a pas été approuvée par les deux validateurs."""
        for move in self:
            if move.sf_pay_locked:
                raise UserError(_(
                    "⛔ Séparation des fonctions\n\n"
                    "Facture : %(m)s\n\n"
                    "Le paiement ne peut être enregistré qu'après le "
                    "circuit de validation : « Soumettre pour paiement » à "
                    "l'échéance, puis approbation par les deux validateurs.",
                    m=move.name or move.display_name))
        return super().action_register_payment()

    def _post(self, soft=True):
        res = super()._post(soft=soft)
        for move in self:
            if move.move_type in ('in_invoice', 'in_refund') \
                    and not move.posted_by_id:
                move.posted_by_id = self.env.user.id
        return res
