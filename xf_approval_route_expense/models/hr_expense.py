# pylint: disable=locally-disabled, duplicate-code
from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
import logging

_logger = logging.getLogger(__name__)


class HrExpense(models.Model):
    _name = "hr.expense"
    _inherit = ["hr.expense", "approval.route.document"]

    # ============================================================
    # FIELDS EXISTANTS
    # ============================================================

    use_approval_route = fields.Selection(
        string="Use Approval Route",
        related="company_id.use_approval_route_expense",
    )

    approval_route_id = fields.Many2one(
        readonly=True,
    )

    all_used_analytic_accounts = fields.Many2many(
        string="All Used Analytic Accounts",
        comodel_name="account.analytic.account",
        compute="_compute_all_used_analytic_accounts",
    )

    # ============================================================
    # FIELDS AJOUTÉS (REJET)
    # ============================================================

    rejection_reason = fields.Text(string="Raison du rejet")

    state = fields.Selection(
        selection_add=[("rejected", "Rejetée")]
    )

    can_reject = fields.Boolean(
        string="Peut rejeter",
        compute="_compute_can_reject",
        store=False,
    )

    # ============================================================
    # COMPUTES EXISTANTS
    # ============================================================

    @api.depends("analytic_distribution")
    def _compute_all_used_analytic_accounts(self):
        for expense in self:
            analytic_account_ids = []
            if expense.analytic_distribution:
                aa_keys = expense.analytic_distribution.keys()
                for aa_key in aa_keys:
                    aa_ids = aa_key.split(",")
                    analytic_account_ids += list(map(int, aa_ids))
            expense.all_used_analytic_accounts = list(set(analytic_account_ids))

    # ============================================================
    # COMPUTES AJOUTÉS (REJET)
    # ============================================================

    @api.depends("state", "approval_route_stage_ids")
    def _compute_can_reject(self):
        for expense in self:
            expense.can_reject = (
                expense.state not in ("approved", "done", "rejected")
                and expense._is_current_user_approver()
            )

    # ============================================================
    # SELECTION AUTO DU CIRCUIT SELON LE MONTANT
    # ============================================================

    def _get_approval_route_for_amount(self, amount):
        """Retourne le circuit d'approbation correspondant au montant TTC donné,
        selon les règles de tranches configurées pour la société de la dépense.
        Renvoie un recordset vide si aucune règle ne correspond.
        """
        self.ensure_one()
        amount = amount or 0.0
        company = self.company_id or self.env.company
        rules = self.env["expense.approval.route.amount.rule"].search(
            [
                ("company_id", "=", company.id),
                ("amount_min", "<=", amount),
                "|",
                ("amount_max", "=", 0.0),
                ("amount_max", ">=", amount),
            ],
            order="sequence, amount_min",
        )
        for rule in rules:
            route = rule.approval_route_id
            if route and route.model == self._name:
                return route
        return self.env["approval.route"]

    def _assign_approval_route_by_amount(self):
        """Affecte automatiquement le circuit d'approbation en fonction du montant,
        uniquement si aucun circuit n'est déjà sélectionné.
        """
        for expense in self:
            company = expense.company_id or self.env.company
            amount = expense.total_amount or expense.total_amount_currency or 0.0
            nb_rules = self.env["expense.approval.route.amount.rule"].search_count(
                [("company_id", "=", company.id)]
            )
            _logger.info(
                "ROUTE_AUTO expense=%s use_route=%s societe=%s(%s) montant=%s "
                "route_actuelle=%s nb_regles_societe=%s",
                expense.id, expense.use_approval_route, company.name, company.id,
                amount, expense.approval_route_id.id, nb_rules,
            )
            if expense.approval_route_id:
                continue
            if not expense.use_approval_route or expense.use_approval_route == "no":
                _logger.info("ROUTE_AUTO expense=%s : option societe='%s' -> abandon.", expense.id, expense.use_approval_route)
                continue
            route = expense._get_approval_route_for_amount(amount)
            if route:
                expense.approval_route_id = route.id
                _logger.info("ROUTE_AUTO expense=%s : circuit '%s' (id=%s) affecte.", expense.id, route.name, route.id)
            else:
                _logger.warning(
                    "ROUTE_AUTO expense=%s : AUCUNE regle ne correspond au montant %s pour la societe %s(%s).",
                    expense.id, amount, company.name, company.id,
                )

    @api.model_create_multi
    def create(self, vals_list):
        expenses = super().create(vals_list)
        for expense, vals in zip(expenses, vals_list):
            # Ne pas écraser un circuit choisi manuellement à la création.
            if vals.get("approval_route_id"):
                continue
            expense._assign_approval_route_by_amount()
        return expenses

    # ============================================================
    # SUBMIT (CODE DE BASE)
    # ============================================================

    def action_submit(self):
        for expense in self:
            # Filet de sécurité : si l'approbation par route est active mais qu'aucun
            # circuit n'a été choisi, on le sélectionne automatiquement selon le montant.
            if (
                expense.use_approval_route != "no"
                and not expense.approval_route_id
            ):
                expense._assign_approval_route_by_amount()

            if (
                expense.state == "draft"
                and expense.use_approval_route != "no"
                and expense.approval_route_id
            ):
                expense.generate_approval_route()
                if expense.next_approval_stage_id:
                    expense.write({"state": "submitted"})
                    expense._action_send_to_approve()
                else:
                    super(HrExpense, expense).action_submit()
            else:
                super(HrExpense, expense).action_submit()

    # ============================================================
    # APPROBATION (CODE DE BASE)
    # ============================================================

    def _get_cannot_approve_reason(self):
        reasons_per_record_id = {}
        for expense in self:
            if (
                expense.use_approval_route != "no"
                and expense.approval_route_id
                and expense.is_under_approval
            ):
                approvers = expense.current_approval_stage_id.user_ids
                names = approvers.mapped("name")
                reasons_per_record_id[expense.id] = _(
                    "This expense must be approved/refused by %s",
                    " or ".join(names),
                )
            else:
                reasons = super(HrExpense, expense)._get_cannot_approve_reason()
                if expense.id in reasons:
                    reasons_per_record_id[expense.id] = reasons[expense.id]
        return reasons_per_record_id

    @api.depends_context("uid")
    @api.depends("employee_id", "approval_route_id", "current_approval_stage_id")
    def _compute_can_approve(self):
        for expense in self:
            if (
                expense.use_approval_route != "no"
                and expense.approval_route_id
                and expense.is_under_approval
            ):
                expense.can_approve = expense.is_current_approver
            else:
                super(HrExpense, expense)._compute_can_approve()

    def _check_can_approve(self):
        for expense in self:
            if (
                expense.use_approval_route != "no"
                and expense.approval_route_id
                and expense.is_under_approval
            ):
                if not expense._is_fully_approved():
                    approvers = expense.current_approval_stage_id.user_ids
                    if self.env.user not in approvers and not self.env.is_superuser():
                        raise AccessError(
                            _("Cette note doit être approuvée par %s")
                            % " ou ".join(approvers.mapped("name"))
                        )
            else:
                super(HrExpense, expense)._check_can_approve()

    def action_approve(self):
        approval_expenses = self.browse()
        for expense in self:
            if (
                expense.use_approval_route != "no"
                and expense.approval_route_id
                and expense.is_under_approval
            ):
                expense._action_approve()
                approval_expenses |= expense
                if expense._is_fully_approved():
                    expense._do_approve(False)

        residual_expenses = self - approval_expenses
        if residual_expenses:
            return super(HrExpense, residual_expenses).action_approve()
        return None

    def action_reset(self):
        self._clear_approval_stages()
        return super().action_reset()

    # ============================================================
    # =====================  REJET  ===============================
    # ============================================================

    def _is_current_user_approver(self):
        self.ensure_one()
        for stage in self.approval_route_stage_ids:
            if self.env.user in stage.user_ids:
                return True
        return False

    def _is_fully_approved(self):
        self.ensure_one()
        return all(
            stage.state in ("approved", "done")
            for stage in self.approval_route_stage_ids
        )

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

    def _send_rejection_email(self, reason):
        for expense in self:
            user = expense.create_uid
            if not user or not user.partner_id or not user.partner_id.email:
                continue

            body = _(
                "Bonjour %(name)s,\n\n"
                "Votre note de frais %(expense)s a été rejetée.\n\n"
                "Rejetée par : %(rejected_by)s\n"
                "Raison : %(reason)s\n\n"
                "Merci.",
                name=user.name,
                expense=expense.name,
                rejected_by=self.env.user.name,
                reason=reason,
            )

            expense.message_post(
                body=body,
                partner_ids=[user.partner_id.id],
                message_type="notification",
            )

    def button_reject(self):
        for expense in self:
            if expense.state in ("approved", "done"):
                raise ValidationError(_("Impossible de rejeter une note validée."))

            if expense.state == "rejected":
                raise ValidationError(_("Cette note est déjà rejetée."))

            if not expense._is_current_user_approver():
                raise AccessError(_("Vous n'êtes pas autorisé à rejeter cette note de frais."))

        return {
            "name": _("Rejeter la note de frais"),
            "type": "ir.actions.act_window",
            "res_model": "hr.expense.reject.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_expense_id": self.id},
        }


# ============================================================
# WIZARD REJET
# ============================================================

class HrExpenseRejectWizard(models.TransientModel):
    _name = "hr.expense.reject.wizard"
    _description = "Rejeter une note de frais"

    expense_id = fields.Many2one("hr.expense", required=True)
    reason = fields.Text(string="Raison du rejet", required=True)

    def action_confirm_reject(self):
        self.ensure_one()
        expense = self.expense_id

        if not expense._is_current_user_approver():
            raise AccessError(_("Vous n'êtes pas autorisé à rejeter cette note de frais."))

        expense._reject_all_approval_stages(self.reason)

        expense.write({
            "state": "rejected",
            "rejection_reason": self.reason,
        })

        expense._send_rejection_email(self.reason)

        expense.message_post(
            body=_(
                "❌ Note de frais rejetée par %(user)s\nRaison : %(reason)s",
                user=self.env.user.name,
                reason=self.reason,
            )
        )

        return {"type": "ir.actions.client", "tag": "reload"}
