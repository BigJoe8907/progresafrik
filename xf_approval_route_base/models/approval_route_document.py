from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.misc import format_datetime
from odoo.tools.safe_eval import safe_eval

from . import selection


class ApprovalRouteDocument(models.AbstractModel):
    _name = "approval.route.document"
    _description = "Document Approval"

    _sub_records_o2m_fields = None

    approval_route_id = fields.Many2one(
        string="Approval Route", comodel_name="approval.route", domain=lambda self: [("model", "=", self._name)]
    )
    approval_route_stage_ids = fields.One2many(
        string="Approval Stages",
        comodel_name="approval.route.document.stage",
        inverse_name="res_id",
        domain=lambda self: [("res_model", "=", self._name)],
        readonly=True,
    )
    current_approval_stage_id = fields.Many2one(
        string="Current Approval Stage",
        comodel_name="approval.route.document.stage",
        compute="_compute_approval_stage",
        store=True,
        compute_sudo=True,
    )
    next_approval_stage_id = fields.Many2one(
        string="Next Approval Stage",
        comodel_name="approval.route.document.stage",
        compute="_compute_approval_stage",
        store=True,
        compute_sudo=True,
    )
    is_under_approval = fields.Boolean(
        string="Is Under Approval",
        compute="_compute_approval_stage",
        store=True,
        compute_sudo=True,
        help="True if document is waiting approval",
    )
    is_approval_received = fields.Boolean(
        string="Is Approval Received",
        compute="_compute_approval_stage",
        store=True,
        compute_sudo=True,
        help="True if document received approval from at least one approver",
    )
    is_fully_approved = fields.Boolean(
        string="Is Fully Approved",
        compute="_compute_approval_stage",
        store=True,
        compute_sudo=True,
        help="True if document received approval from all approvers",
    )
    is_current_approver = fields.Boolean(
        string="Is Current Approver",
        compute="_compute_is_current_approver",
        search="_search_is_current_approver",
    )

    @api.depends("approval_route_stage_ids", "approval_route_stage_ids.state")
    def _compute_approval_stage(self):
        for record in self:
            stages = record.approval_route_stage_ids
            next_stages = stages.filtered(lambda s: s.state == selection.APPROVAL_STATE_TO_APPROVE)
            record.next_approval_stage_id = next_stages[0] if next_stages else None

            current_stage = stages.filtered(lambda s: s.state == selection.APPROVAL_STATE_PENDING)
            record.current_approval_stage_id = current_stage[0] if current_stage else None

            approved_stages = stages.filtered(lambda s: s.state == selection.APPROVAL_STATE_APPROVED)
            record.is_approval_received = len(approved_stages)

            record.is_under_approval = bool(next_stages or current_stage)
            record.is_fully_approved = record._is_fully_approved()

    def _is_fully_approved(self):
        self.ensure_one()
        return set(self.approval_route_stage_ids.mapped("state")) == {selection.APPROVAL_STATE_APPROVED}

    @api.depends("current_approval_stage_id", "next_approval_stage_id")
    def _compute_is_current_approver(self):
        for record in self:
            user = self.env.user
            is_super = self.env.is_superuser()
            # Consider user an approver if present in any approval stage that still needs approval
            pending_states = (selection.APPROVAL_STATE_TO_APPROVE, selection.APPROVAL_STATE_PENDING)
            in_any = bool(record.approval_route_stage_ids.filtered(lambda s: (s.state in pending_states) and (user in s.user_ids)))
            record.is_current_approver = bool(in_any or is_super)

    def _search_is_current_approver(self, operator, value):
        if operator in ("=", "in"):
            return [("current_approval_stage_id.user_ids", "in", value)]
        if operator in ("!=", "not in"):
            return [("current_approval_stage_id.user_ids", "not in", value)]
        return []

    # ------------------------------------------------------------------
    # Helpers used by the PDF reports (purchase order, expense report)
    # ------------------------------------------------------------------
    def _get_approval_decisions(self):
        """All recorded decisions: {user_id: {"decision": str, "date": val}}.

        ``decisions`` is a JSON dict per stage; values are either a plain
        decision string (legacy) or {"decision": ..., "date": ...}.
        """
        self.ensure_one()
        result = {}
        for stage in self.approval_route_stage_ids:
            decisions = stage.decisions or {}
            if not isinstance(decisions, dict):
                continue
            for user_id, value in decisions.items():
                if isinstance(value, dict):
                    result[int(user_id)] = {
                        "decision": value.get("decision"),
                        "date": value.get("date"),
                    }
                else:
                    result[int(user_id)] = {"decision": value, "date": None}
        return result

    def get_actual_approvers(self):
        """Users who effectively APPROVED the document (for the reports)."""
        self.ensure_one()
        user_ids = [
            user_id
            for user_id, value in self._get_approval_decisions().items()
            if value.get("decision") == selection.APPROVAL_STATE_APPROVED
        ]
        return self.env["res.users"].sudo().browse(user_ids).exists()

    def get_display_approvers(self):
        """Employees (signature, job) of the actual approvers, for display
        on the PDF reports. Empty recordset if hr is not installed."""
        self.ensure_one()
        if "hr.employee" not in self.env:
            return []
        employees = self.env["hr.employee"].sudo()
        result = employees
        for user in self.get_actual_approvers():
            employee = employees.search([("user_id", "=", user.id)], limit=1)
            if employee and employee not in result:
                result |= employee
        return result

    def get_approval_datetime(self, employee):
        """Formatted date/time at which this employee (or user) approved,
        in the user's timezone, or False if unknown."""
        self.ensure_one()
        user = getattr(employee, "user_id", None) or employee
        if not user:
            return False
        value = self._get_approval_decisions().get(user.id, {}).get("date")
        if not value:
            return False
        try:
            dt = fields.Datetime.to_datetime(
                str(value).replace("T", " ").split(".")[0].split("+")[0]
            )
        except ValueError:
            return False
        if not dt:
            return False
        return format_datetime(self.env, dt)

    @api.model
    def check_field_access_rights(self, operation, field_names):
        if operation == "write":
            self._check_locked_fields(field_names)
        return super().check_field_access_rights(operation, field_names)

    def _write(self, vals):
        self._check_locked_fields(vals.keys())
        return super()._write(vals)

    def _check_locked_fields(self, field_names):
        for record in self:
            if not record.is_under_approval and not record.is_approval_received:
                # Skip if the document has not been approved by any approver yet
                continue
            approval_route = record.approval_route_id
            if not approval_route.lock_fields:
                # Skip if the option is disabled
                continue
            locked_fields = set(record.approval_route_id.sudo().locked_fields.mapped("name"))
            if set(field_names) & locked_fields:
                reason = ""
                if record.is_approval_received:
                    reason = _(", as approval has been received from one or more approvers.")
                elif record.is_under_approval:
                    reason = _(", as it is currently under approval.")
                msg = [
                    _("The document locking option is enabled in the approval workflow settings."),
                    _("This document cannot be modified %s") % reason,
                ]
                raise AccessError("\n".join(msg))

    def _action_approve(self):
        self.action_make_decision(selection.APPROVAL_STATE_APPROVED)

    def _action_reject(self):
        self.action_make_decision(selection.APPROVAL_STATE_REJECTED)

    def action_make_decision(self, decision):
        for record in self:
            # Allow a user to approve any stage they belong to, even if it's not the current stage
            user = self.env.user
            pending_states = (selection.APPROVAL_STATE_TO_APPROVE, selection.APPROVAL_STATE_PENDING)
            approval_stage = record.approval_route_stage_ids.filtered(lambda s: (s.state in pending_states) and (user in s.user_ids))
            approval_stage = approval_stage[0] if approval_stage else None
            if not approval_stage:
                raise UserError(_("This %s is not under approval or you are not an approver!") % self._description)

            approvers = approval_stage.user_ids
            names = approvers.mapped("name")
            if user not in approvers and not self.env.is_superuser():
                raise AccessError(_("This %s must be approved by %s") % (self._description, " or ".join(names)))

            # New logic: ensure the employee holding the job "Chef Achat" approves first
            try:
                # Find if any of the document approvers holds the job 'Chef Achat'
                all_approvers = record.approval_route_stage_ids.mapped("user_ids")
                # try to detect job containing both 'chef' and 'achat' to be robust
                chef_employees = self.env["hr.employee"].search([
                    ("user_id", "in", all_approvers.ids),
                    ("job_id.name", "ilike", "chef"),
                    ("job_id.name", "ilike", "achat"),
                ])
                # fallback: also accept job name 'chef achat' directly
                if not chef_employees:
                    chef_employees = self.env["hr.employee"].search([
                        ("user_id", "in", all_approvers.ids),
                        ("job_id.name", "ilike", "chef achat"),
                    ])
                chef_user = chef_employees[0].user_id if chef_employees else None
                # If there is a Chef Achat among approvers and current user is not that chef,
                # require that the Chef Achat already approved somewhere before allowing others.
                if chef_user and chef_user.id != self.env.user.id:
                    chef_approved = False
                    for stage in record.approval_route_stage_ids:
                        decs = stage.decisions or {}
                        val = decs.get(str(chef_user.id))
                        if val:
                            if isinstance(val, dict):
                                if val.get("decision") == selection.APPROVAL_STATE_APPROVED:
                                    chef_approved = True
                                    break
                            elif val == selection.APPROVAL_STATE_APPROVED:
                                chef_approved = True
                                break
                    if not chef_approved:
                        raise UserError(_("Le Chef Achat n'a pas encore approuvé."))
            except UserError:
                raise
            except Exception:
                # Fail-safe: if hr.employee model is missing or any other error occurs,
                # do not block the normal approval flow.
                pass
            decisions = approval_stage.decisions or {}
            # store decision together with timestamp to keep approval datetime
            decisions[str(self.env.user.id)] = {
                "decision": decision,
                "date": fields.Datetime.now(),
            }
            approval_stage.decisions = decisions

            record.message_post(body=_("%s %s by %s") % (self._description, decision, self.env.user.name))

            if decision == selection.APPROVAL_STATE_APPROVED:
                # If user approved document, state is changed according to approval type (one or all)
                # Validation decisive : pilotee UNIQUEMENT par la case "Validation
                # decisive" (is_decisive) du role d'approbation. Auparavant, tout
                # poste dont le libelle contenait "direct" (ex. "DIRECTION FINANCE
                # ET COMPTABILITE") ou un role nomme "Directrice" etait traite comme
                # decisif AVANT meme de regarder la case — ce qui ignorait un
                # decochage. Desormais seule la case is_decisive fait foi.
                try:
                    is_decisive_approval = bool(
                        self.env["approval.role"].sudo().search_count([
                            ("is_decisive", "=", True),
                            ("user_ids", "in", self.env.user.id),
                        ])
                    )
                except Exception:
                    is_decisive_approval = False

                if is_decisive_approval:
                    # When a director approves, record only the director's decision.
                    # Do not create decisions for other approvers (avoid falsifying signatures).
                    pending_states = (selection.APPROVAL_STATE_TO_APPROVE, selection.APPROVAL_STATE_PENDING)
                    pending_stages = record.approval_route_stage_ids.filtered(lambda s: s.state in pending_states)
                    for stage in pending_stages:
                        # preserve existing decisions, set only for the director user
                        stage_decisions = stage.decisions or {}
                        stage_decisions[str(self.env.user.id)] = {
                            "decision": decision,
                            "date": fields.Datetime.now(),
                        }
                        stage.sudo().decisions = stage_decisions
                        # mark the stage as approved so workflow continues, but without adding others' decisions
                        stage.sudo().state = decision
                else:
                    if approval_stage.approval_type == selection.APPROVAL_TYPE_ONE:
                        approval_stage.state = decision
                    elif approval_stage.approval_type == selection.APPROVAL_TYPE_ALL:
                        decisions_set = set()
                        for approver in approvers:
                            approver_decision = decisions.get(str(approver.id), selection.APPROVAL_STATE_PENDING)
                            # Decisions are stored as {"decision": ..., "date": ...}
                            # (new format) or as a plain string (legacy). Extract the
                            # decision string so it stays hashable for the set.
                            if isinstance(approver_decision, dict):
                                approver_decision = approver_decision.get(
                                    "decision", selection.APPROVAL_STATE_PENDING
                                )
                            decisions_set.add(approver_decision)
                        # If all approvers approved document, state is changed as "approved", else as "pending"
                        approval_stage.state = decision if decisions_set == {decision} else selection.APPROVAL_STATE_PENDING
            elif decision == selection.APPROVAL_STATE_REJECTED:
                # If user rejected document, state is changed as "rejected"
                approval_stage.state = decision

            if record._is_fully_approved():
                record.message_post(body=_("%s was fully approved", self._description))
            elif approval_stage.state == selection.APPROVAL_STATE_APPROVED and record.next_approval_stage_id:
                record._action_send_to_approve()

    def _action_send_to_approve(self):
        for record in self:
            # use sudo as purchase user cannot update purchase.order.approver
            message_body = _("""
            Dear colleagues,
            You have been requested to approve the %s "%s"
            """) % (self._description, record.display_name)
            partners = record.next_approval_stage_id.user_ids.mapped("partner_id")
            record.message_post(body=message_body, partner_ids=partners.ids)
            record.next_approval_stage_id.sudo().state = "pending"

    def _get_globals_dict(self):
        return {
            "self": self,
            "env": self.env,
            "user": self.env.user,
        }

    def compute_custom_condition(self, approval_stage):
        self.ensure_one()
        globals_dict = self._get_globals_dict()
        if not approval_stage.condition_code:
            return True
        try:
            # Odoo 19 : safe_eval recopie toujours les variables (dont
            # "result") dans le contexte ; l'ancien nocopy=True y est refusé.
            safe_eval(approval_stage.condition_code, globals_dict, mode="exec")
            return bool(globals_dict["result"])
        except Exception as e:
            raise UserError(_("Wrong condition code defined for %s. Error: %s", approval_stage.display_name, e)) from e

    def compute_amount_condition(self, approval_stage):
        self.ensure_one()
        if (
            not approval_stage.condition_amount_field_id
            or not approval_stage.condition_amount_operator
            or not approval_stage.condition_amount_currency_id
        ):
            return True

        monetary_field = self._fields[approval_stage.condition_amount_field_id.name]
        monetary_currency_field = monetary_field.get_currency_field(self)

        # Convert amount from document to approval stage currency
        amount = self[monetary_currency_field]._convert(
            getattr(self, approval_stage.condition_amount_field_id.name),  # amount from document
            approval_stage.condition_amount_currency_id,  # approval stage currency
            approval_stage.approval_route_id.company_id,
            fields.Date.context_today(self),
        )
        if approval_stage.condition_amount_operator == selection.AMOUNT_TERM_LE_OPERATOR:
            return amount <= approval_stage.condition_amount
        if approval_stage.condition_amount_operator == selection.AMOUNT_TERM_GE_OPERATOR:
            return amount >= approval_stage.condition_amount

        return True

    def compute_m2m_condition(self, approval_stage, relation_type):
        m2m_field = approval_stage[f"condition_{relation_type}_field_id"]
        m2m_operator = approval_stage[f"condition_{relation_type}_operator"]
        m2m_condition_records = approval_stage[f"condition_{relation_type}_ids"]
        if not m2m_field or not m2m_operator or not m2m_condition_records:
            return True

        m2m_records = self[m2m_field.name]

        if m2m_operator == selection.M2M_POSITIVE_TERM_OPERATOR:
            return bool(m2m_records & m2m_condition_records)
        if m2m_operator == selection.M2M_NEGATIVE_TERM_OPERATOR:
            return not bool(m2m_records & m2m_condition_records)
        return False

    def _clear_approval_stages(self):
        for record in self:
            if record.approval_route_stage_ids:
                # reset approval stages
                record.approval_route_stage_ids.unlink()

    def generate_approval_route(self):
        """Generate approval route for order
        :return:
        """
        for record in self:
            if not record.approval_route_id:
                continue
            record._clear_approval_stages()

            for approval_stage in record.approval_route_id.sudo().stage_ids:
                if not approval_stage.use_custom_conditions:
                    # If custom conditions are not set, just add approval stage for the document
                    record.add_document_stage(approval_stage)
                    continue
                # Else, compute if the approval stage is applicable for that document
                amount_condition = record.compute_amount_condition(approval_stage)
                if not amount_condition:
                    continue
                m2m_condition = True
                for m2m_relation_type in approval_stage._m2m_relation_types:
                    m2m_condition = record.compute_m2m_condition(approval_stage, m2m_relation_type)
                    if not m2m_condition:
                        break
                if not m2m_condition:
                    continue

                custom_condition = record.compute_custom_condition(approval_stage)
                if not custom_condition:
                    continue
                # If all custom conditions are met, add approval stage for the document
                record.add_document_stage(approval_stage)

    def add_document_stage(self, approval_stage):
        """Add approval stage for the document
        :param object approval_stage: approval.route.stage
        :return:
        """
        self.ensure_one()
        self.env["approval.route.document.stage"].create(
            {
                "res_model": self._name,
                "res_id": self.id,
                "sequence": approval_stage.sequence,
                "name": approval_stage.name,
                "user_ids": [Command.set(approval_stage.computed_user_ids.ids)],
                "approval_type": approval_stage.approval_type,
                "state": selection.APPROVAL_STATE_TO_APPROVE,
            }
        )


class ApprovalRouteDocumentStage(models.Model):
    _name = "approval.route.document.stage"
    _description = "Document Approval Stage"
    _order = "sequence, id"

    res_model = fields.Char(
        string="Related Document Model Name",
        required=True,
        index=True,
    )
    res_id = fields.Many2oneReference(
        string="Related Document ID",
        required=True,
        index=True,
        model_field="res_model",
    )
    sequence = fields.Integer(
        string="Sequence",
        default=1,
    )
    name = fields.Char(
        string="Stage",
        required=True,
    )
    user_ids = fields.Many2many(
        string="Approvers",
        comodel_name="res.users",
        relation="approval_route_document_stage_users",
        column1="document_stage_id",
        column2="user_id",
    )
    approval_type = fields.Selection(
        string="Approval Type",
        selection=selection.APPROVAL_TYPES,
        default=selection.APPROVAL_TYPE_ONE,
    )
    decisions = fields.Json(
        string="Decisions (Serialized)",
    )
    decisions_summary = fields.Text(
        string="Decisions (Summary)",
        compute="_compute_decisions_summary",
    )
    state = fields.Selection(
        string="Status",
        selection=selection.APPROVAL_STATES,
        readonly=True,
        required=True,
        default=selection.APPROVAL_STATE_TO_APPROVE,
    )

    @api.depends("decisions")
    def _compute_decisions_summary(self):
        for stage in self:
            summary = ""
            if isinstance(stage.decisions, dict):
                # If there is at least one decision generate user-friendly summary
                for user_id, decision_val in stage.decisions.items():
                    user = stage.user_ids.filtered_domain([("id", "=", int(user_id))])
                    # support both legacy string decisions and new dict with date
                    if isinstance(decision_val, dict):
                        dec = decision_val.get("decision")
                    else:
                        dec = decision_val
                    summary += f"* {user.name}: {dec} \n"
            stage.decisions_summary = summary
