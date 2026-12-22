# -*- coding: utf-8 -*-
# from odoo import http


# class NormaForPosOdoo(http.Controller):
#     @http.route('/norma_for_pos_odoo/norma_for_pos_odoo', auth='public')
#     def index(self, **kw):
#         return "Hello, world"

#     @http.route('/norma_for_pos_odoo/norma_for_pos_odoo/objects', auth='public')
#     def list(self, **kw):
#         return http.request.render('norma_for_pos_odoo.listing', {
#             'root': '/norma_for_pos_odoo/norma_for_pos_odoo',
#             'objects': http.request.env['norma_for_pos_odoo.norma_for_pos_odoo'].search([]),
#         })

#     @http.route('/norma_for_pos_odoo/norma_for_pos_odoo/objects/<model("norma_for_pos_odoo.norma_for_pos_odoo"):obj>', auth='public')
#     def object(self, obj, **kw):
#         return http.request.render('norma_for_pos_odoo.object', {
#             'object': obj
#         })
