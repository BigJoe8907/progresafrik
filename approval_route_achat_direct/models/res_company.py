# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    use_approval_route_avance = fields.Selection(
        string="Circuit d'approbation des achats directs",
        selection=[("no", "Non"), ("optional", "Facultatif"),
                   ("required", "Obligatoire")],
        default="no",
        help="Facultatif : la demande peut porter un circuit d'approbation. "
             "Obligatoire : elle doit en porter un pour etre confirmee.")


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    use_approval_route_avance = fields.Selection(
        string="Circuit d'approbation des achats directs",
        related="company_id.use_approval_route_avance",
        readonly=False)
