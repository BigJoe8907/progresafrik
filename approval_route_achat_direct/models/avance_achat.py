# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class AvanceAchat(models.Model):
    """Branche la demande d'achat direct sur le moteur de circuits
    d'approbation dynamiques, pour que ces approbations se pilotent au meme
    endroit que celles des bons de commande."""

    _inherit = ["avance.achat", "approval.route.document"]

    use_approval_route = fields.Selection(
        related="company_id.use_approval_route_avance",
        string="Circuit d'approbation")

    approval_route_id = fields.Many2one(readonly=True)

    approver_names = fields.Char(
        string="Approuvee par", compute="_compute_approver_names", store=True)

    can_reject = fields.Boolean(compute="_compute_can_reject")

    # ------------------------------------------------------------------
    # Calculs
    # ------------------------------------------------------------------
    @api.depends("approval_route_stage_ids.decisions",
                 "approval_route_stage_ids.state")
    def _compute_approver_names(self):
        Users = self.env["res.users"]
        for avance in self:
            user_ids = set()
            for stage in avance.approval_route_stage_ids:
                for uid, val in (stage.decisions or {}).items():
                    if isinstance(val, dict) and val.get("date"):
                        user_ids.add(int(uid))
            avance.approver_names = ", ".join(
                Users.browse(list(user_ids)).mapped("name"))

    @api.depends("state")
    def _compute_can_reject(self):
        for avance in self:
            avance.can_reject = avance.state in ("to_approve", "approved")

    # ------------------------------------------------------------------
    # Droits d'approbation
    # ------------------------------------------------------------------
    def _check_approver_rights(self):
        """Quand un circuit pilote la demande, c'est lui qui designe les
        approbateurs : le role statique n'est plus le seul juge."""
        remaining = self.env["avance.achat"]
        for avance in self:
            if avance.current_approval_stage_id and avance.is_current_approver:
                continue
            remaining |= avance
        if remaining:
            super(AvanceAchat, remaining)._check_approver_rights()

    # ------------------------------------------------------------------
    # Circuit
    # ------------------------------------------------------------------
    def _check_route_required(self):
        for avance in self:
            if avance.use_approval_route == "required" \
                    and not avance.approval_route_id:
                raise ValidationError(_(
                    "Un circuit d'approbation est obligatoire sur les "
                    "demandes d'achat direct : renseignez-le avant de "
                    "confirmer."))

    def _notify_approvers(self):
        """Quand un circuit est en place, c'est lui qui notifie l'etape en
        cours : inutile d'alerter en plus tout le role statique."""
        self.ensure_one()
        if self.approval_route_id:
            return
        return super()._notify_approvers()

    def action_confirm(self):
        self._check_route_required()
        res = super().action_confirm()
        for avance in self:
            if avance.state != "to_approve" or not avance.approval_route_id:
                continue
            avance.generate_approval_route()
            if avance.next_approval_stage_id:
                avance._action_send_to_approve()
        return res

    def action_approve(self):
        """Tant que le circuit n'est pas alle a son terme, l'approbation
        enregistree fait avancer les etapes sans autoriser la demande."""
        to_authorize = self.env["avance.achat"]
        for avance in self:
            if not avance.current_approval_stage_id:
                to_authorize |= avance
                continue
            avance._check_approver_rights()
            avance._action_approve()
            avance.invalidate_recordset()
            if avance._is_fully_approved():
                to_authorize |= avance
        if to_authorize:
            super(AvanceAchat, to_authorize).action_approve()
        return True

    def action_reset_draft(self):
        self._clear_approval_stages()
        return super().action_reset_draft()

    # ------------------------------------------------------------------
    # Refus
    # ------------------------------------------------------------------
    def _reject_all_approval_stages(self, reason):
        """Marque comme rejetees les etapes qui n'avaient pas encore
        tranche, en conservant les decisions deja prises."""
        now = fields.Datetime.now()
        for stage in self.approval_route_stage_ids:
            decisions = dict(stage.decisions or {})
            for uid, val in decisions.items():
                if isinstance(val, dict) and val.get("date"):
                    continue
                decisions[uid] = {
                    "user_id": int(uid),
                    "date": now,
                    "comment": _("Rejete : %s") % reason,
                }
            stage.write({"decisions": decisions, "state": "rejected"})

    def _apply_refusal(self, reason):
        self.ensure_one()
        if self.approval_route_stage_ids:
            self._reject_all_approval_stages(reason)
        return super()._apply_refusal(reason)
