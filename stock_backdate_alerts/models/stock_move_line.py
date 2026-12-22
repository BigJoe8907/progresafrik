# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


def check_backdate(date):
    """Verifie que la date d'effet n'est pas dans le futur."""
    if date and date > fields.Datetime.now():
        raise UserError(_(
            "La date d'effet ne peut pas etre dans le futur."
        ))


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    date_backdating = fields.Datetime(
        string="Date d'effet (antidatage)",
        help="Date a laquelle ce mouvement doit etre enregistre dans le stock. "
             "Si renseignee, prevaut sur la date de validation.",
    )

    @api.onchange('date_backdating')
    def _onchange_date_backdating(self):
        check_backdate(self.date_backdating)
