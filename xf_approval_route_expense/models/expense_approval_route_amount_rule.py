# pylint: disable=locally-disabled, duplicate-code
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ExpenseApprovalRouteAmountRule(models.Model):
    """Règle d'affectation automatique d'un circuit d'approbation de note de
    frais en fonction d'une tranche de montant.

    Exemple : montant de 1 à 10000 -> Circuit A, de 10000.01 à 50000 -> Circuit B, etc.
    """

    _name = "expense.approval.route.amount.rule"
    _description = "Circuit d'approbation des dépenses par tranche de montant"
    _order = "company_id, sequence, amount_min"

    name = fields.Char(
        string="Libellé",
        compute="_compute_name",
        store=True,
    )
    sequence = fields.Integer(
        string="Séquence",
        default=10,
        help="Ordre d'évaluation des règles (la première correspondance gagne).",
    )
    active = fields.Boolean(
        string="Actif",
        default=True,
    )
    company_id = fields.Many2one(
        string="Société",
        comodel_name="res.company",
        required=True,
        index=True,
        default=lambda self: self.env.company,
    )
    amount_min = fields.Float(
        string="Montant minimum",
        required=True,
        default=0.0,
        help="Montant TTC minimum (inclus) de la dépense pour appliquer ce circuit.",
    )
    amount_max = fields.Float(
        string="Montant maximum",
        default=0.0,
        help="Montant TTC maximum (inclus). Mettre 0 pour aucune limite supérieure.",
    )
    approval_route_id = fields.Many2one(
        string="Circuit d'approbation",
        comodel_name="approval.route",
        required=True,
        domain=[("model", "=", "hr.expense")],
        ondelete="cascade",
        help="Circuit d'approbation à appliquer aux dépenses de cette tranche de montant.",
    )

    @api.depends("amount_min", "amount_max", "approval_route_id")
    def _compute_name(self):
        for rule in self:
            if rule.amount_max:
                tranche = _("%(min)s à %(max)s", min=rule.amount_min, max=rule.amount_max)
            else:
                tranche = _("à partir de %(min)s", min=rule.amount_min)
            route = rule.approval_route_id.name or _("(aucun)")
            rule.name = _("%(tranche)s → %(route)s", tranche=tranche, route=route)

    @api.constrains("amount_min", "amount_max")
    def _check_amounts(self):
        for rule in self:
            if rule.amount_min < 0 or rule.amount_max < 0:
                raise ValidationError(_("Les montants ne peuvent pas être négatifs."))
            if rule.amount_max and rule.amount_max < rule.amount_min:
                raise ValidationError(
                    _("Le montant maximum doit être supérieur ou égal au montant minimum.")
                )
