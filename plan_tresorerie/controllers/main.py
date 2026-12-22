# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import content_disposition, request


XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


class TresorerieExport(http.Controller):

    @http.route('/plan_tresorerie/export/<int:plan_id>', type='http',
                auth='user')
    def export_xlsx(self, plan_id, **kwargs):
        """Classeur Excel d'une version du plan, avec les droits de
        l'utilisateur (regles multi-societe comprises)."""
        plan = request.env['tresorerie.plan'].browse(plan_id).exists()
        if not plan:
            raise request.not_found()
        plan.check_access('read')
        contenu = plan._export_xlsx()
        return request.make_response(contenu, headers=[
            ('Content-Type', XLSX),
            ('Content-Disposition', content_disposition(plan._nom_export())),
        ])

    @http.route('/plan_tresorerie/scenario/<int:scenario_id>', type='http',
                auth='user')
    def export_scenario_xlsx(self, scenario_id, **kwargs):
        scenario = request.env['tresorerie.scenario'].browse(
            scenario_id).exists()
        if not scenario:
            raise request.not_found()
        contenu = scenario._export_xlsx()
        return request.make_response(contenu, headers=[
            ('Content-Type', XLSX),
            ('Content-Disposition', content_disposition(
                scenario._nom_export())),
        ])
