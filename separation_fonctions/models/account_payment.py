# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    # ------------------------------------------------------------------
    # Workflow « Dépassement de seuil » (plafonds espèces)
    # ------------------------------------------------------------------
    sf_enabled = fields.Boolean(
        related='company_id.sf_enabled',
        string="Séparation des fonctions active")
    sf_over_state = fields.Selection([
        ('none', "—"),
        ('submitted', "Dépassement soumis"),
        ('first_approved', "Dépassement validé 1/2"),
        ('approved', "Dépassement approuvé"),
    ], string="Dépassement de seuil", default='none', copy=False,
        tracking=True,
        help="Un paiement espèces qui dépasse le plafond journalier ou "
             "hebdomadaire ne peut être validé qu'après approbation du "
             "dépassement par les deux validateurs.")
    sf_over_submitted_by_id = fields.Many2one(
        'res.users', string="Dépassement soumis par", readonly=True,
        copy=False)
    sf_over_approver1_id = fields.Many2one(
        'res.users', string="Dépassement validé par (1)", readonly=True,
        copy=False)
    sf_over_approver2_id = fields.Many2one(
        'res.users', string="Dépassement validé par (2)", readonly=True,
        copy=False)
    sf_over_needed = fields.Boolean(
        compute='_compute_sf_over_needed', string="Seuil dépassé")
    sf_over_can_approve = fields.Boolean(
        compute='_compute_sf_over_can_approve', string="Peut approuver")
    sf_over_invoice_ids = fields.Many2many(
        'account.move', 'sf_over_payment_move_rel', 'payment_id', 'move_id',
        string="Factures à lettrer", copy=False, readonly=True,
        help="Factures d'origine (assistant « Payer ») : elles seront "
             "lettrées automatiquement à la validation du paiement, une "
             "fois le dépassement approuvé.")

    @api.depends('amount', 'journal_id', 'date', 'partner_type',
                 'payment_type', 'company_id.sf_enabled')
    def _compute_sf_over_needed(self):
        for payment in self:
            payment.sf_over_needed = bool(
                payment._sf_cash_limit_violation())

    @api.depends('sf_over_state', 'company_id.sf_enabled')
    @api.depends_context('uid')
    def _compute_sf_over_can_approve(self):
        uid = self.env.uid
        for payment in self:
            company = payment.company_id
            payment.sf_over_can_approve = company.sf_enabled and (
                (payment.sf_over_state == 'submitted'
                 and company.sf_payment_validator1_id.id == uid)
                or (payment.sf_over_state == 'first_approved'
                    and company.sf_payment_validator2_id.id == uid))

    def write(self, vals):
        """Toute modification du montant / journal / date / fournisseur
        invalide une approbation de dépassement déjà obtenue."""
        reset_needed = ({'amount', 'journal_id', 'date', 'partner_id'}
                        & set(vals)) and 'sf_over_state' not in vals
        res = super().write(vals)
        if reset_needed:
            to_reset = self.filtered(lambda p: p.sf_over_state != 'none')
            if to_reset:
                super(AccountPayment, to_reset).write({
                    'sf_over_state': 'none',
                    'sf_over_submitted_by_id': False,
                    'sf_over_approver1_id': False,
                    'sf_over_approver2_id': False,
                })
        return res

    def action_sf_over_submit(self):
        """Soumet le dépassement de seuil à la double approbation."""
        for payment in self:
            if not payment.company_id.sf_enabled:
                raise UserError(_(
                    "La séparation des fonctions n'est pas activée sur la "
                    "société %(c)s.", c=payment.company_id.name))
            if payment.state != 'draft':
                raise UserError(_("Seul un paiement en brouillon peut être "
                                  "soumis."))
            if payment.sf_over_state != 'none':
                raise UserError(_("Ce dépassement est déjà dans le circuit "
                                  "d'approbation."))
            if not payment._sf_cash_limit_violation():
                raise UserError(_("Ce paiement ne dépasse aucun seuil : "
                                  "validez-le normalement."))
            v1 = payment.company_id.sf_payment_validator1_id
            v2 = payment.company_id.sf_payment_validator2_id
            if not v1 or not v2:
                raise UserError(_(
                    "Définissez les DEUX validateurs de paiement sur la "
                    "société (onglet « Séparation des fonctions »)."))
            payment.write({'sf_over_state': 'submitted',
                           'sf_over_submitted_by_id': self.env.uid})
            payment.activity_schedule(
                'mail.mail_activity_data_todo', user_id=v1.id,
                summary=_("Approuver un dépassement de seuil espèces"),
                note=_("Paiement espèces au-delà du plafond : "
                       "approbation 1/2 attendue."))
            payment.message_post(body=_(
                "Dépassement de seuil soumis par %(u)s. En attente de "
                "l'approbation de %(v)s (1/2).",
                u=self.env.user.name, v=v1.name))

    def action_sf_over_approve(self):
        for payment in self:
            v1 = payment.company_id.sf_payment_validator1_id
            v2 = payment.company_id.sf_payment_validator2_id
            if payment.sf_over_state == 'submitted':
                if self.env.uid != v1.id:
                    raise UserError(_(
                        "Seul %(v)s (validateur 1) peut effectuer la "
                        "première approbation.", v=v1.name or '—'))
                payment.write({'sf_over_state': 'first_approved',
                               'sf_over_approver1_id': self.env.uid})
                payment.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=v2.id,
                    summary=_("Approuver un dépassement de seuil espèces"),
                    note=_("Approbation 2/2 attendue pour autoriser le "
                           "paiement au-delà du plafond."))
                payment.message_post(body=_(
                    "Dépassement approuvé 1/2 par %(u)s. En attente de "
                    "l'approbation de %(v)s (2/2).",
                    u=self.env.user.name, v=v2.name))
            elif payment.sf_over_state == 'first_approved':
                if self.env.uid != v2.id:
                    raise UserError(_(
                        "Seul %(v)s (validateur 2) peut effectuer la "
                        "seconde approbation.", v=v2.name or '—'))
                payment.write({'sf_over_state': 'approved',
                               'sf_over_approver2_id': self.env.uid})
                submitter = payment.sf_over_submitted_by_id
                payment.message_post(
                    body=_(
                        "Dépassement de seuil approuvé (2/2) par %(u)s : "
                        "le paiement peut maintenant être validé malgré "
                        "le plafond.", u=self.env.user.name),
                    partner_ids=submitter.partner_id.ids)
                if submitter:
                    payment.activity_schedule(
                        'mail.mail_activity_data_todo',
                        user_id=submitter.id,
                        summary=_("Dépassement de seuil approuvé"),
                        note=_("Votre demande de dépassement de seuil a "
                               "été approuvée par les deux validateurs. "
                               "Vous pouvez confirmer le paiement."))
            else:
                raise UserError(_("Ce paiement n'est pas en attente "
                                  "d'approbation de dépassement."))

    def action_sf_over_refuse(self):
        for payment in self:
            v_ids = (payment.company_id.sf_payment_validator1_id.id,
                     payment.company_id.sf_payment_validator2_id.id)
            if payment.sf_over_state not in ('submitted', 'first_approved'):
                raise UserError(_("Ce paiement n'est pas en attente "
                                  "d'approbation de dépassement."))
            if self.env.uid not in v_ids:
                raise UserError(_("Seuls les validateurs désignés peuvent "
                                  "refuser le dépassement."))
            submitter = payment.sf_over_submitted_by_id
            payment.write({'sf_over_state': 'none',
                           'sf_over_submitted_by_id': False,
                           'sf_over_approver1_id': False,
                           'sf_over_approver2_id': False})
            payment.message_post(
                body=_("Dépassement de seuil refusé par %(u)s.",
                       u=self.env.user.name),
                partner_ids=submitter.partner_id.ids)

    # ------------------------------------------------------------------
    # Validation du paiement
    # ------------------------------------------------------------------
    def action_post(self):
        """Controles de separation des fonctions a la validation du paiement
        fournisseur :
        * Role Comptable : ne valide JAMAIS de paiement.
        * Comptable != Payeur (qui a comptabilise la facture).
        * Createur fournisseur != Payeur.
        * Plafonds especes journalier / hebdomadaire (mode especes
          uniquement) — sauf depassement approuve par les 2 validateurs.
        """
        current_user = self.env.user
        current_uid = current_user.id
        for payment in self:
            if not payment.company_id.sf_enabled:
                continue
            if not (payment.partner_type == 'supplier'
                    and payment.payment_type == 'outbound'):
                continue
            # Role Comptable : pas de paiement
            if current_user.has_group(
                    'separation_fonctions.group_sf_comptable'):
                raise UserError(_(
                    "⛔ Separation des fonctions\n\n"
                    "Regle : Comptable ≠ Payeur\n\n"
                    "Votre role est « Comptable » : vous ne pouvez pas "
                    "valider de paiement fournisseur. Le paiement doit etre "
                    "valide par le caissier."))
            # Comptable != Payeur
            for bill in payment.reconciled_bill_ids:
                if bill.posted_by_id and bill.posted_by_id.id == current_uid:
                    raise UserError(_(
                        "⛔ Separation des fonctions\n\n"
                        "Facture : %(bill)s\n"
                        "Regle : Comptable ≠ Payeur\n\n"
                        "Vous ne pouvez pas valider ce paiement car vous "
                        "etes la personne qui a comptabilise la facture. "
                        "Le paiement doit etre valide par une autre personne.",
                        bill=bill.name or bill.display_name,
                    ))
            # Createur du fournisseur != Payeur
            supplier = payment.partner_id.commercial_partner_id
            if supplier and supplier.create_uid \
                    and supplier.create_uid.id == current_uid:
                raise UserError(_(
                    "⛔ Separation des fonctions\n\n"
                    "Fournisseur : %(p)s\n"
                    "Regle : Createur du fournisseur ≠ Payeur\n\n"
                    "Vous ne pouvez pas valider un paiement envers ce "
                    "fournisseur car vous etes la personne qui l'a cree. "
                    "Le paiement doit etre valide par une autre personne.",
                    p=supplier.display_name,
                ))
            # Plafonds especes (sauf depassement approuve)
            violation = payment._sf_cash_limit_violation()
            if violation:
                if payment.sf_over_state == 'approved':
                    payment.message_post(body=_(
                        "Paiement validé malgré le dépassement de seuil "
                        "(approuvé par %(a)s et %(b)s).",
                        a=payment.sf_over_approver1_id.name or '—',
                        b=payment.sf_over_approver2_id.name or '—'))
                else:
                    raise UserError(violation + _(
                        "\n\nPour payer malgré tout, cliquez sur "
                        "« Soumettre dépassement de seuil » : le paiement "
                        "sera possible après l'approbation des deux "
                        "validateurs."))
        res = super().action_post()
        # Lettrage automatique avec les factures d'origine (assistant
        # « Payer ») pour les paiements passés par le circuit de
        # dépassement — best-effort : n'empêche jamais la validation.
        for payment in self.filtered(
                lambda p: p.sf_over_invoice_ids and p.move_id):
            try:
                lines = (payment.move_id.line_ids
                         + payment.sf_over_invoice_ids.line_ids).filtered(
                    lambda l: l.account_id.account_type == 'liability_payable'
                    and not l.reconciled)
                if lines:
                    lines.reconcile()
            except Exception:
                payment.message_post(body=_(
                    "Lettrage automatique avec les factures d'origine "
                    "impossible : lettrez manuellement."))
        return res

    def _sf_cash_limit_violation(self):
        """Renvoie le message de dépassement (journalier ou hebdomadaire)
        si ce paiement fournisseur EN ESPÈCES dépasserait un plafond,
        sinon False."""
        self.ensure_one()
        if not (self.partner_type == 'supplier'
                and self.payment_type == 'outbound'):
            return False
        return self.company_id.sf_cash_violation_message(
            self.journal_id, self.amount,
            self.date or fields.Date.context_today(self),
            exclude_payment_id=self.id or None)
