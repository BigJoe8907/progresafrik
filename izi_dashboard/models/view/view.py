# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class View(models.Model):
    _inherit = 'ir.ui.view'
    type = fields.Selection(
        selection_add=[
            ('izianalysis', 'IZI Analysis'),
            ('izidashboard', 'IZI Dashboard'),
        ]
    )

    def _get_view_info(self):
        return {
            'izianalysis': {'icon': 'fa fa-tachometer'},
            'izidashboard': {'icon': 'fa fa-tachometer'}
        } | super()._get_view_info()

class ActWindow(models.Model):
    _inherit = 'ir.actions.act_window'

    izi_default_action = fields.Boolean('IZI Default Action', default=False)
    
# class ActWindowView(models.Model):
#     _inherit = 'ir.actions.act_window.view'
#     view_mode = fields.Selection(
#         selection_add=[
#             ('izianalysis', 'IZI Analysis'),
#             ('izidashboard', 'IZI Dashboard'),
#         ],
#         ondelete={
#             'izianalysis': 'cascade',
#             'izidashboard': 'cascade',
#         }
#     )
