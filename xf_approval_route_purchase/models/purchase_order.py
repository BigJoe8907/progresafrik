# pylint: disable=locally-disabled, duplicate-code
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class PurchaseOrder(models.Model):
    _inherit = ["purchase.order", "approval.route.document"]

    RESPONSABLE_EMAIL = "sjosephine@ejroseywell.com"
    DG_EMAIL = "aanicet@ejroseywell.com"

    # ============================================================
    # FIELDS
    # ============================================================

    use_approval_route = fields.Selection(
        related="company_id.use_approval_route_purchase",
        string="Use Approval Route",
    )

    approval_route_id = fields.Many2one(readonly=True)

    all_used_products = fields.Many2many(
        "product.product", compute="_compute_all_used_products"
    )

    all_used_analytic_accounts = fields.Many2many(
        "account.analytic.account", compute="_compute_all_used_analytic_accounts"
    )

    approver_names = fields.Char(
        string="Approved By",
        compute="_compute_approver_names",
        store=True,
    )

    rejection_reason = fields.Text(string="Raison du rejet")

    state = fields.Selection(
        selection_add=[("rejected", "Rejetée")]
    )

    can_reject = fields.Boolean(
        compute="_compute_can_reject",
        store=True
    )

    # ============================================================
    # COMPUTES
    # ============================================================

    @api.depends("state")
    def _compute_can_reject(self):
        for order in self:
            order.can_reject = order.state not in ("purchase", "rejected")

    @api.depends("order_line.product_id")
    def _compute_all_used_products(self):
        for order in self:
            order.all_used_products = order.order_line.mapped("product_id")

    @api.depends("order_line.analytic_distribution")
    def _compute_all_used_analytic_accounts(self):
        for order in self:
            ids = []
            for line in order.order_line:
                if line.analytic_distribution:
                    for key in line.analytic_distribution.keys():
                        ids += [int(x) for x in key.split(",") if x.strip().isdigit()]
            order.all_used_analytic_accounts = list(set(ids))

    @api.depends("approval_route_stage_ids.decisions", "approval_route_stage_ids.state")
    def _compute_approver_names(self):
        Users = self.env["res.users"]
        for order in self:
            user_ids = set()
            for stage in order.approval_route_stage_ids:
                for uid, val in (stage.decisions or {}).items():
                    if isinstance(val, dict) and val.get("date"):
                        user_ids.add(int(uid))
            order.approver_names = ", ".join(
                Users.browse(list(user_ids)).mapped("name")
            )

    # ============================================================
    # UTILITAIRES
    # ============================================================

    def _get_user_by_email(self, email):
        return self.env["res.users"].search([("login", "=", email)], limit=1)

    def _is_current_user_approver(self):
        self.ensure_one()
        user = self.env.user

        for stage in self.approval_route_stage_ids:
            if user in stage.user_ids:
                return True

        return False

    def _is_user_approved(self, user):
        self.ensure_one()
        if not user:
            return False
        key = str(user.id)
        for stage in self.approval_route_stage_ids:
            val = (stage.decisions or {}).get(key)
            if isinstance(val, dict) and val.get("date"):
                return True
        return False

    def _is_fully_approved(self):
        self.ensure_one()
        return all(
            stage.state in ("approved", "done")
            for stage in self.approval_route_stage_ids
        )

    # ============================================================
    # BLOQUER APPROBATION SI REJETÉ
    # ============================================================

    def _approval_allowed(self):
        for order in self:
            if order.state == "rejected":
                return False
        return True

    # ============================================================
    # REJET DES NON-APPROUVÉS
    # ============================================================

    def _reject_all_approval_stages(self, reason):
        now = fields.Datetime.now()

        for stage in self.approval_route_stage_ids:
            decisions = dict(stage.decisions or {})

            for uid, val in decisions.items():
                if isinstance(val, dict) and val.get("date"):
                    continue

                decisions[uid] = {
                    "user_id": int(uid),
                    "date": now,
                    "comment": f"REJETÉ — {reason}",
                }

            stage.write({
                "decisions": decisions,
                "state": "rejected",
            })

            if hasattr(stage, "recompute_state"):
                stage.recompute_state()
            if hasattr(stage, "_compute_state"):
                stage._compute_state()

    # ============================================================
    # EMAIL AU DEMANDEUR
    # ============================================================

    def _send_rejection_email(self, reason):
        for order in self:
            user = order.create_uid
            if not user or not user.partner_id or not user.partner_id.email:
                continue

            body = f"""
Bonjour {user.name},

Votre demande de prix {order.name} a été rejetée.
Rejeté par : {self.env.user.name}
Raison : {reason}

Merci.
            """

            order.message_post(
                body=body,
                partner_ids=[user.partner_id.id],
                message_type="notification",
            )

    # ============================================================
    # AUTO-APPROBATION DES STADES RESTANTS (FIX RPC_ERROR)
    # ============================================================

    def _auto_approve_remaining(self):
        """Marquer automatiquement comme approuvés tous les stades restants."""
        now = fields.Datetime.now()
        user = self.env.user

        for stage in self.approval_route_stage_ids:
            if stage.state in ("approved", "done"):
                continue

            decisions = dict(stage.decisions or {})

            for approver in stage.user_ids:
                key = str(approver.id)
                val = decisions.get(key)

                if isinstance(val, dict) and val.get("date"):
                    continue

                decisions[key] = {
                    "user_id": approver.id,
                    "date": now,
                    "comment": _("Auto-approbation par %s") % user.name,
                }

            stage.write({
                "decisions": decisions,
                "state": "approved",
            })

            if hasattr(stage, "recompute_state"):
                stage.recompute_state()
            if hasattr(stage, "_compute_state"):
                stage._compute_state()

    # ============================================================
    # APPROBATION PERSONNALISÉE
    # ============================================================

    def _action_approve(self):
        self.ensure_one()

        if self.state == "rejected":
            raise ValidationError("Cette commande est rejetée.")

        responsable = self._get_user_by_email(self.RESPONSABLE_EMAIL)
        dg = self._get_user_by_email(self.DG_EMAIL)
        current_user = self.env.user

        if responsable and current_user != responsable:
            if not self._is_user_approved(responsable):
                raise ValidationError(
                    "La Responsable des Achats doit obligatoirement approuver en premier."
                )

        super()._action_approve()

        self.invalidate_recordset()
        self.env.cr.flush()

        if dg and current_user == dg and self._is_user_approved(responsable):
            self._auto_approve_remaining()

        return True

    # ============================================================
    # WORKFLOW STANDARD
    # ============================================================

    def button_approve(self, force=False):
        for order in self:
            if order.state == "rejected":
                raise ValidationError("Commande rejetée.")

            do_super = True

            if order.state in ("draft", "sent") and order.approval_route_id:
                order.generate_approval_route()
                if order.next_approval_stage_id:
                    do_super = False
                    order.write({"state": "to approve"})
                    order._action_send_to_approve()

            elif order.current_approval_stage_id:
                order._action_approve()
                do_super = order._is_fully_approved()

            if do_super:
                super(PurchaseOrder, order).button_approve(force)

            order._compute_approver_names()

        return {}

    def button_draft(self):
        self._clear_approval_stages()
        return super().button_draft()

    # ============================================================
    # BOUTON REJETER
    # ============================================================

    def button_reject(self):
        for order in self:
            if order.state == "purchase":
                raise ValidationError("Impossible de rejeter une commande validée.")

            if order.state == "rejected":
                raise ValidationError("Commande déjà rejetée.")

            if not order._is_current_user_approver():
                raise ValidationError(
                    "Vous n'êtes pas autorisé à rejeter cette commande."
                )

        return {
            "name": "Rejeter la commande",
            "type": "ir.actions.act_window",
            "res_model": "purchase.order.reject.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_order_id": self.id},
        }


# ============================================================
# WIZARD DE REJET
# ============================================================

class PurchaseOrderRejectWizard(models.TransientModel):
    _name = "purchase.order.reject.wizard"
    _description = "Rejeter une commande"

    order_id = fields.Many2one("purchase.order", required=True)
    reason = fields.Text(string="Raison", required=True)

    def action_confirm_reject(self):
        order = self.order_id

        if not order._is_current_user_approver():
            raise ValidationError(
                "Vous n'êtes pas autorisé à rejeter cette commande."
            )

        order._reject_all_approval_stages(self.reason)

        order.write({
            "state": "rejected",
            "rejection_reason": self.reason
        })

        order._send_rejection_email(self.reason)

        order.message_post(
            body=f"❌ Commande rejetée par {self.env.user.name}<br/>Raison : {self.reason}"
        )

        return {"type": "ir.actions.client", "tag": "reload"}
