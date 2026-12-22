# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import plaintext2html

from odoo.addons.xf_approval_route_base.models import selection

# Ce qui a été contrôlé est exactement ce qui sera approuvé : ces champs
# sont figés tant que la commande attend une décision.
LOCKED_ORDER_FIELDS = {
    'partner_id', 'partner_ref', 'currency_id', 'order_line', 'date_order',
    'date_planned', 'payment_term_id', 'fiscal_position_id', 'incoterm_id',
    'picking_type_id', 'dest_address_id', 'company_id', 'approval_route_id',
}
# Une fois approuvée et verrouillée, la commande garde ses conditions ; le
# contenu des lignes est protégé au niveau des lignes.
LOCKED_CONFIRMED_ORDER_FIELDS = {
    'partner_id', 'currency_id', 'payment_term_id', 'fiscal_position_id',
    'company_id', 'approval_route_id',
}
# Traçabilité : écrite par le module seul (en sudo), jamais par un appel.
CIRCUIT_FIELDS = {
    'circuit_submit_uid', 'circuit_submit_date', 'circuit_control_uid',
    'circuit_control_date', 'circuit_approve_uid', 'circuit_approve_date',
    'circuit_sent_uid', 'circuit_sent_date', 'circuit_correction_pending',
    'circuit_correction_reason', 'circuit_correction_uid',
    'circuit_correction_date', 'circuit_correction_count',
    'circuit_refuse_reason', 'circuit_refuse_uid', 'circuit_refuse_date',
    'approval_route_stage_ids',
}

ACTIVITY_CONTROL = 'circuit_commande_achat.mail_act_circuit_control'
ACTIVITY_APPROVAL = 'circuit_commande_achat.mail_act_circuit_approval'
ACTIVITY_CORRECTION = 'circuit_commande_achat.mail_act_circuit_correction'
ACTIVITY_TRANSMIT = 'circuit_commande_achat.mail_act_circuit_transmit'
DECISION_ACTIVITIES = [ACTIVITY_CONTROL, ACTIVITY_APPROVAL]
CIRCUIT_ACTIVITIES = DECISION_ACTIVITIES + [ACTIVITY_CORRECTION,
                                            ACTIVITY_TRANSMIT]


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    circuit_enabled = fields.Boolean(
        related='company_id.circuit_achat_enabled')
    circuit_step = fields.Selection([
        ('preparation', "En préparation"),
        ('correction', "En correction"),
        ('control', "En contrôle"),
        ('approval', "En approbation"),
        ('approved', "Approuvée"),
        ('cancel', "Annulée"),
    ], string="Étape du circuit", compute='_compute_circuit_step',
        store=True, index=True)
    circuit_is_final_stage = fields.Boolean(
        compute='_compute_circuit_step', store=True,
        help="L'étape en cours est la dernière du circuit : l'approbation "
             "qui confirme la commande.")
    circuit_waiting_user_ids = fields.Many2many(
        related='current_approval_stage_id.user_ids',
        string="Décision attendue de")
    circuit_can_decide = fields.Boolean(
        compute='_compute_circuit_rights')
    circuit_can_withdraw = fields.Boolean(
        compute='_compute_circuit_rights')

    # Traçabilité : qui a fait quoi, et quand.
    circuit_submit_uid = fields.Many2one(
        'res.users', string="Soumise par", readonly=True, copy=False)
    circuit_submit_date = fields.Datetime(
        string="Soumise le", readonly=True, copy=False)
    circuit_control_uid = fields.Many2one(
        'res.users', string="Contrôlée par", readonly=True, copy=False)
    circuit_control_date = fields.Datetime(
        string="Contrôlée le", readonly=True, copy=False)
    circuit_approve_uid = fields.Many2one(
        'res.users', string="Approuvée par", readonly=True, copy=False)
    circuit_approve_date = fields.Datetime(
        string="Approuvée le", readonly=True, copy=False)
    circuit_sent_uid = fields.Many2one(
        'res.users', string="Transmise au fournisseur par", readonly=True,
        copy=False)
    circuit_sent_date = fields.Datetime(
        string="Transmise au fournisseur le", readonly=True, copy=False)
    circuit_correction_pending = fields.Boolean(
        string="Correction demandée", readonly=True, copy=False)
    circuit_correction_reason = fields.Text(
        string="Motif de la dernière correction", readonly=True, copy=False)
    circuit_correction_uid = fields.Many2one(
        'res.users', string="Renvoyée en correction par", readonly=True,
        copy=False)
    circuit_correction_date = fields.Datetime(
        string="Renvoyée en correction le", readonly=True, copy=False)
    circuit_correction_count = fields.Integer(
        string="Renvois en correction", readonly=True, copy=False)
    circuit_refuse_reason = fields.Text(
        string="Motif du refus", readonly=True, copy=False)
    circuit_refuse_uid = fields.Many2one(
        'res.users', string="Refusée par", readonly=True, copy=False)
    circuit_refuse_date = fields.Datetime(
        string="Refusée le", readonly=True, copy=False)

    # ------------------------------------------------------------------
    # Calculs
    # ------------------------------------------------------------------
    @api.depends('state', 'circuit_correction_pending',
                 'current_approval_stage_id', 'approval_route_stage_ids')
    def _compute_circuit_step(self):
        for order in self:
            current = order.current_approval_stage_id
            order.circuit_is_final_stage = bool(current) \
                and current == order._circuit_final_stage()
            if order.state in ('draft', 'sent'):
                step = 'correction' if order.circuit_correction_pending \
                    else 'preparation'
            elif order.state == 'to approve':
                step = 'approval' if order.circuit_is_final_stage \
                    else 'control'
            elif order.state == 'purchase':
                step = 'approved'
            else:
                step = 'cancel'
            order.circuit_step = step

    @api.depends('state', 'current_approval_stage_id', 'circuit_submit_uid',
                 'user_id', 'circuit_enabled')
    @api.depends_context('uid')
    def _compute_circuit_rights(self):
        user = self.env.user
        for order in self:
            waiting = order.circuit_enabled and order.state == 'to approve'
            order.circuit_can_decide = waiting \
                and user in order.current_approval_stage_id.user_ids \
                and user not in order._circuit_preparers() \
                and not order._circuit_has_decided(user)
            order.circuit_can_withdraw = waiting \
                and user in (order.circuit_submit_uid | order.user_id)

    def _circuit_final_stage(self):
        self.ensure_one()
        return self.approval_route_stage_ids.sorted(
            lambda s: (s.sequence, s.id))[-1:]

    def _circuit_preparers(self):
        """Ceux qui ont préparé la commande et ne peuvent donc pas en
        décider : l'auteur de la soumission et l'acheteur (le créateur pour
        une commande soumise avant l'activation du circuit)."""
        self.ensure_one()
        return (self.circuit_submit_uid or self.create_uid) | self.user_id

    def _circuit_has_decided(self, user):
        """Une même personne ne décide qu'une fois par cycle."""
        self.ensure_one()
        key = str(user.id)
        return any(
            isinstance((stage.decisions or {}).get(key), dict)
            for stage in self.approval_route_stage_ids
            if stage != self.current_approval_stage_id)

    # ------------------------------------------------------------------
    # Protection des données : rien du circuit ne s'écrit par un appel
    # direct, seul le module (en sudo) fait avancer la commande.
    # ------------------------------------------------------------------
    def _circuit_check_not_locked(self, field_names=None):
        """Refuse la modification des commandes en attente de décision et,
        pour ``field_names`` donnés, des commandes approuvées verrouillées."""
        if self.env.su:
            return
        locked = self.filtered(
            lambda o: o.circuit_enabled and o.state == 'to approve')
        if field_names is not None:
            locked |= self.filtered(
                lambda o: o.circuit_enabled and o.state == 'purchase'
                and o.locked)
        if locked:
            raise UserError(_(
                "La commande %s est en cours de contrôle, d'approbation ou "
                "déjà approuvée : elle ne peut plus être modifiée. Pour la "
                "corriger, faites-la renvoyer en correction (ou déverrouiller "
                "par un responsable Achats si elle est approuvée).",
                ", ".join(locked.mapped('name'))))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                if CIRCUIT_FIELDS.intersection(vals):
                    raise AccessError(_(
                        "Les informations du circuit de validation ne se "
                        "saisissent pas."))
        orders = super().create(vals_list)
        if not self.env.su and orders.filtered(
                lambda o: o.circuit_enabled
                and o.state in ('to approve', 'purchase')):
            raise UserError(_(
                "Une commande ne peut être créée qu'en demande de prix : elle "
                "doit passer par le contrôle et l'approbation."))
        return orders

    def write(self, vals):
        if not self.env.su:
            circuit = self.filtered('circuit_enabled')
            if circuit:
                if CIRCUIT_FIELDS.intersection(vals):
                    raise AccessError(_(
                        "Les informations du circuit de validation ne se "
                        "modifient pas."))
                if vals.get('state') in ('to approve', 'purchase'):
                    raise UserError(_(
                        "Une commande ne devient « À approuver » ou « Bon de "
                        "commande » que par le circuit de validation."))
                if 'locked' in vals and not vals['locked'] \
                        and not self.env.user.has_group(
                            'purchase.group_purchase_manager'):
                    raise AccessError(_(
                        "Seul un responsable Achats peut déverrouiller une "
                        "commande approuvée."))
                if LOCKED_ORDER_FIELDS.intersection(vals):
                    circuit._circuit_check_not_locked()
                if LOCKED_CONFIRMED_ORDER_FIELDS.intersection(vals):
                    circuit._circuit_check_not_locked(field_names=vals)
        return super().write(vals)

    def generate_approval_route(self):
        """Le circuit génère lui-même ses étapes, à la soumission."""
        if not self.env.su and any(self.mapped('circuit_enabled')):
            raise UserError(_(
                "Les étapes du circuit sont générées à la soumission."))
        return super().generate_approval_route()

    def _clear_approval_stages(self):
        circuit = self.filtered('circuit_enabled')
        if circuit:
            super(PurchaseOrder, circuit.sudo())._clear_approval_stages()
        return super(PurchaseOrder, self - circuit)._clear_approval_stages()

    def action_make_decision(self, decision):
        """Méthode du moteur d'origine, appelable directement : sans objet
        pour une commande du circuit, qui ne décide que par ses boutons."""
        if any(self.mapped('circuit_enabled')):
            raise UserError(_(
                "Utilisez les boutons du circuit (Valider le contrôle, "
                "Approuver, Renvoyer en correction, Refuser)."))
        return super().action_make_decision(decision)

    def button_reject(self):
        if any(self.mapped('circuit_enabled')):
            raise UserError(_(
                "Utilisez « Renvoyer en correction » ou « Refuser »."))
        return super().button_reject()

    def button_unlock(self):
        if any(self.mapped('circuit_enabled')) and not self.env.su \
                and not self.env.user.has_group(
                    'purchase.group_purchase_manager'):
            raise AccessError(_(
                "Seul un responsable Achats peut déverrouiller une commande "
                "approuvée."))
        return super().button_unlock()

    def button_cancel(self):
        res = super().button_cancel()
        self.filtered('circuit_enabled').activity_unlink(CIRCUIT_ACTIVITIES)
        return res

    def button_draft(self):
        res = super().button_draft()
        circuit = self.filtered('circuit_enabled')
        if circuit:
            circuit.activity_unlink(CIRCUIT_ACTIVITIES)
            circuit.sudo().write({
                'circuit_refuse_reason': False,
                'circuit_refuse_uid': False,
                'circuit_refuse_date': False,
            })
        return res

    # ------------------------------------------------------------------
    # Soumission et décisions
    # ------------------------------------------------------------------
    def button_approve(self, force=False):
        """Point de passage unique : le bouton Confirmer standard y aboutit
        (soumission), les boutons de décision aussi. Appelé directement
        (RPC, action de masse), il ne permet pas de sauter une étape."""
        circuit = self.filtered('circuit_enabled')
        others = self - circuit
        if others:
            super(PurchaseOrder, others).button_approve(force)
        for order in circuit:
            if order.state in ('draft', 'sent'):
                order._circuit_submit()
            elif order.state == 'to approve':
                order._circuit_decide()
            else:
                raise UserError(_(
                    "La commande %s n'attend aucune décision.", order.name))
        return {}

    def _circuit_submit(self):
        self.ensure_one()
        route = self.company_id.circuit_achat_route_id
        if not route:
            raise UserError(_(
                "Aucun circuit n'est défini pour les commandes fournisseurs "
                "de %s (Achats > Configuration > Paramètres).",
                self.company_id.name))
        error = self._confirmation_error_message()
        if error:
            raise UserError(error)
        self.order_line.with_context(
            validate_analytic=True)._validate_analytic_distribution()
        user = self.env.user
        # Le circuit de la société s'impose : l'acheteur ne le choisit pas.
        order = self.sudo()
        order.write({'approval_route_id': route.id})
        order.generate_approval_route()
        self._circuit_check_stages(user)
        order.write({
            'state': 'to approve',
            'circuit_submit_uid': user.id,
            'circuit_submit_date': fields.Datetime.now(),
            'circuit_control_uid': False,
            'circuit_control_date': False,
            'circuit_approve_uid': False,
            'circuit_approve_date': False,
            'circuit_sent_uid': False,
            'circuit_sent_date': False,
            'circuit_correction_pending': False,
        })
        self.activity_unlink(CIRCUIT_ACTIVITIES)
        self.message_post(body=_(
            "Commande soumise au contrôle par %s.", user.name))
        self._action_send_to_approve()

    def _circuit_check_stages(self, submitter):
        """Chaque étape doit pouvoir être tranchée par quelqu'un d'autre que
        ceux qui ont préparé la commande : mieux vaut le dire maintenant
        qu'une commande bloquée plus tard."""
        stages = self.approval_route_stage_ids
        if not stages:
            raise UserError(_(
                "Le circuit « %s » ne comporte aucune étape applicable à "
                "cette commande : elle ne peut pas être confirmée sans "
                "contrôle ni approbation.",
                self.approval_route_id.display_name))
        preparers = submitter | self.user_id
        for stage in stages:
            deciders = stage.user_ids - preparers
            blocked = not deciders or (
                stage.approval_type == selection.APPROVAL_TYPE_ALL
                and stage.user_ids & preparers)
            if blocked:
                raise UserError(_(
                    "Personne ne pourrait trancher l'étape « %(stage)s » : "
                    "%(people)s a préparé la commande et ne peut pas en "
                    "décider. Confiez la préparation (acheteur, soumission) "
                    "à quelqu'un d'autre.",
                    stage=stage.name,
                    people=", ".join(
                        (stage.user_ids & preparers).mapped('name'))))

    def _action_send_to_approve(self):
        """Notifie l'étape suivante par une activité (le moteur d'origine
        se limite à un message en anglais)."""
        circuit = self.filtered('circuit_enabled')
        if self - circuit:
            super(PurchaseOrder, self - circuit)._action_send_to_approve()
        for order in circuit:
            stage = order.next_approval_stage_id
            if not stage:
                continue
            stage.sudo().state = selection.APPROVAL_STATE_PENDING
            if stage == order._circuit_final_stage():
                activity = ACTIVITY_APPROVAL
                summary = _("Approuver la commande %s", order.name)
            else:
                activity = ACTIVITY_CONTROL
                summary = _("Contrôler la commande %s", order.name)
            for approver in stage.user_ids - order._circuit_preparers():
                order.activity_schedule(
                    activity, user_id=approver.id, summary=summary)
            order.message_post(body=_(
                "En attente de l'étape « %(stage)s » : %(users)s.",
                stage=stage.name,
                users=", ".join(stage.user_ids.mapped('name'))))

    def _circuit_check_decider(self):
        """Seul un approbateur de l'étape EN COURS décide, jamais celui qui a
        préparé la commande, et une seule fois par cycle. Renvoie l'étape en
        cours."""
        self.ensure_one()
        stage = self.current_approval_stage_id
        user = self.env.user
        if not self.circuit_enabled or self.state != 'to approve' \
                or not stage:
            raise UserError(_(
                "La commande %s n'attend aucune décision.", self.name))
        if user not in stage.user_ids:
            raise UserError(_(
                "La commande %(order)s attend la décision de l'étape "
                "« %(stage)s » (%(users)s).",
                order=self.name, stage=stage.name,
                users=", ".join(stage.user_ids.mapped('name'))))
        if user in self._circuit_preparers():
            raise UserError(_(
                "Vous avez préparé la commande %s : vous ne pouvez ni la "
                "contrôler ni l'approuver.", self.name))
        if self._circuit_has_decided(user):
            raise UserError(_(
                "Vous avez déjà statué sur la commande %s à une étape "
                "précédente : une autre personne doit décider de celle-ci.",
                self.name))
        return stage

    def _circuit_record_decision(self, stage, decision):
        """Inscrit la décision de l'utilisateur sur l'étape. Renvoie True si
        l'étape est franchie (tous les avis requis sont donnés)."""
        decisions = dict(stage.decisions or {})
        decisions[str(self.env.user.id)] = {
            'decision': decision,
            'date': fields.Datetime.to_string(fields.Datetime.now()),
        }
        vals = {'decisions': decisions}
        done = True
        if stage.approval_type == selection.APPROVAL_TYPE_ALL:
            done = all(
                isinstance(decisions.get(str(u.id)), dict)
                and decisions[str(u.id)].get('decision')
                == selection.APPROVAL_STATE_APPROVED
                for u in stage.user_ids)
        if done:
            vals['state'] = decision
        stage.sudo().write(vals)
        return done

    def _circuit_decide(self):
        self.ensure_one()
        stage = self._circuit_check_decider()
        is_final = stage == self._circuit_final_stage()
        user = self.env.user
        done = self._circuit_record_decision(
            stage, selection.APPROVAL_STATE_APPROVED)
        if done:
            self.activity_unlink(DECISION_ACTIVITIES)
        else:
            self.activity_unlink(DECISION_ACTIVITIES, user_id=user.id)

        now = fields.Datetime.now()
        if is_final:
            audit = {'circuit_approve_uid': user.id,
                     'circuit_approve_date': now}
            body = _("Commande approuvée par %(user)s (étape « %(stage)s »).",
                     user=user.name, stage=stage.name)
        else:
            audit = {'circuit_control_uid': user.id,
                     'circuit_control_date': now}
            body = _("Contrôle validé par %(user)s (étape « %(stage)s »).",
                     user=user.name, stage=stage.name)
        self.sudo().write(audit)
        self.message_post(body=body)

        if not done:
            return
        if self.next_approval_stage_id:
            self._action_send_to_approve()
        elif self._is_fully_approved():
            # Toutes les étapes sont franchies : confirmation standard
            # (passage en bon de commande, réception), puis verrouillage :
            # ce qui part chez le fournisseur est ce qui a été approuvé.
            super(PurchaseOrder, self.sudo()).button_approve()
            if self.state == 'purchase':
                self.sudo().write({'locked': True})
                self.activity_schedule(
                    ACTIVITY_TRANSMIT, user_id=self._circuit_buyer().id,
                    summary=_("Transmettre la commande %s au fournisseur",
                              self.name))
                if hasattr(self, '_run_purchase_alerts'):
                    # Alertes achats : prévues à la confirmation, qui
                    # passe désormais par l'approbation.
                    self._run_purchase_alerts()

    def _circuit_buyer(self):
        self.ensure_one()
        return self.circuit_submit_uid or self.user_id or self.create_uid

    def _circuit_reason_body(self, title, reason):
        return Markup("%s<br/>%s") % (
            title, Markup("<br/>").join(
                [_("Motif :")] + (reason or '').splitlines()))

    def _circuit_send_back(self, reason):
        self.ensure_one()
        self._circuit_check_decider()
        user = self.env.user
        self.activity_unlink(DECISION_ACTIVITIES)
        # Les décisions déjà prises restent dans le fil de discussion ; la
        # soumission suivante repasse par toutes les étapes.
        self._clear_approval_stages()
        self.sudo().write({
            'state': 'draft',
            'circuit_correction_pending': True,
            'circuit_correction_reason': reason,
            'circuit_correction_uid': user.id,
            'circuit_correction_date': fields.Datetime.now(),
            'circuit_correction_count': self.circuit_correction_count + 1,
        })
        self.message_post(body=self._circuit_reason_body(
            _("Commande renvoyée en correction par %s.", user.name), reason))
        self.activity_schedule(
            ACTIVITY_CORRECTION, user_id=self._circuit_buyer().id,
            summary=_("Corriger la commande %s et la soumettre à nouveau",
                      self.name),
            note=plaintext2html(reason))

    def _circuit_refuse(self, reason):
        self.ensure_one()
        stage = self._circuit_check_decider()
        if stage != self._circuit_final_stage():
            raise UserError(_(
                "Seule l'étape d'approbation peut refuser définitivement une "
                "commande. Au contrôle, renvoyez-la en correction."))
        user = self.env.user
        # Pas de décision inscrite sur l'étape : la colonne « Approuvé par »
        # du moteur d'origine compte toute décision datée.
        stage.sudo().state = selection.APPROVAL_STATE_REJECTED
        self.activity_unlink(DECISION_ACTIVITIES)
        self.sudo().write({
            'circuit_refuse_reason': reason,
            'circuit_refuse_uid': user.id,
            'circuit_refuse_date': fields.Datetime.now(),
        })
        self.button_cancel()
        self.message_post(
            body=self._circuit_reason_body(
                _("Commande refusée par %s.", user.name), reason),
            partner_ids=self._circuit_buyer().partner_id.ids)

    # ------------------------------------------------------------------
    # Actions des boutons
    # ------------------------------------------------------------------
    def action_circuit_submit(self):
        return self.button_confirm()

    def action_circuit_validate(self):
        return self.button_approve()

    def action_circuit_send_back(self):
        self.ensure_one()
        self._circuit_check_decider()
        return self._circuit_open_wizard('correction')

    def action_circuit_refuse(self):
        self.ensure_one()
        stage = self._circuit_check_decider()
        if stage != self._circuit_final_stage():
            raise UserError(_(
                "Seule l'étape d'approbation peut refuser définitivement une "
                "commande. Au contrôle, renvoyez-la en correction."))
        return self._circuit_open_wizard('refuse')

    def _circuit_open_wizard(self, decision):
        return {
            'type': 'ir.actions.act_window',
            'name': _("Renvoyer en correction") if decision == 'correction'
            else _("Refuser la commande"),
            'res_model': 'circuit.decision.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_order_id': self.id,
                        'default_decision': decision},
        }

    def action_circuit_withdraw(self):
        """L'acheteur reprend sa commande avant la décision finale : retour
        en préparation, le circuit repartira de la première étape."""
        for order in self:
            if not order.circuit_can_withdraw:
                raise UserError(_(
                    "Seul l'auteur de la soumission ou l'acheteur peut "
                    "retirer la commande %s du circuit.", order.name))
            order.activity_unlink(DECISION_ACTIVITIES)
            order._clear_approval_stages()
            order.sudo().write({'state': 'draft'})
            order.message_post(body=_(
                "Soumission retirée par %s : la commande revient en "
                "préparation.", self.env.user.name))
        return True

    # ------------------------------------------------------------------
    # Transmission au fournisseur
    # ------------------------------------------------------------------
    def message_post(self, **kwargs):
        if self.env.context.get('mark_rfq_as_sent'):
            first_send = self.filtered(
                lambda o: o.circuit_enabled and o.state == 'purchase'
                and not o.circuit_sent_uid)
            if first_send:
                first_send.sudo().write({
                    'circuit_sent_uid': self.env.user.id,
                    'circuit_sent_date': fields.Datetime.now(),
                })
                first_send.activity_unlink([ACTIVITY_TRANSMIT])
        return super().message_post(**kwargs)


class PurchaseOrderRejectWizard(models.TransientModel):
    _inherit = 'purchase.order.reject.wizard'

    def action_confirm_reject(self):
        if self.order_id.circuit_enabled:
            raise UserError(_(
                "Utilisez « Renvoyer en correction » ou « Refuser »."))
        return super().action_confirm_reject()
