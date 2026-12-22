# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ReapproComputeWizard(models.TransientModel):
    _name = 'reappro.compute.wizard'
    _description = "Lancer l'analyse de reapprovisionnement"

    company_id = fields.Many2one(
        'res.company', string="Societe", required=True,
        default=lambda self: self.env.company)
    warehouse_ids = fields.Many2many(
        'stock.warehouse', string="Entrepots", required=True,
        help="L'analyse est menee entrepot par entrepot : une meme reference peut "
             "avoir un rythme de vente et donc un point de commande differents "
             "d'un point de stockage a l'autre.")
    date_from = fields.Date(string="Debut de periode", required=True)
    date_to = fields.Date(string="Fin de periode", required=True)
    source = fields.Selection([
        ('warehouse', "Reglage de chaque entrepot"),
        ('pos', "Ventes au point de vente"),
        ('stock', "Mouvements de stock sortants"),
        ('consumption', "Consommation en production"),
    ], string="Source de la demande", required=True,
        help="« Reglage de chaque entrepot » respecte la source definie sur "
             "chaque fiche entrepot : la superette se pilote sur la caisse, "
             "le magasin de matieres premieres sur la consommation. Choisir "
             "une source precise l'impose a tous les entrepots retenus.")
    sync_orderpoint = fields.Boolean(
        string="Reporter dans les regles de reapprovisionnement",
        help="Met a jour les regles natives d'Odoo avec les points de commande "
             "calcules, pour les references non exclues du pilotage.")

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        company = self.env['res.company'].browse(
            values.get('company_id')) or self.env.company
        today = fields.Date.context_today(self)
        values.setdefault('date_to', today)
        values.setdefault(
            'date_from', today - timedelta(days=max(company.reappro_period_days, 14)))
        values.setdefault('source', 'warehouse')
        values.setdefault('sync_orderpoint', company.reappro_auto_orderpoint)
        if 'warehouse_ids' in fields_list and not values.get('warehouse_ids'):
            warehouses = self.env['stock.warehouse'].search(
                [('company_id', '=', company.id)])
            values['warehouse_ids'] = [(6, 0, warehouses.ids)]
        return values

    @api.onchange('company_id')
    def _onchange_company_id(self):
        if not self.company_id:
            return
        today = fields.Date.context_today(self)
        self.date_to = today
        self.date_from = today - timedelta(
            days=max(self.company_id.reappro_period_days, 14))
        self.source = 'warehouse'
        self.sync_orderpoint = self.company_id.reappro_auto_orderpoint
        self.warehouse_ids = self.env['stock.warehouse'].search(
            [('company_id', '=', self.company_id.id)])

    def action_compute(self):
        self.ensure_one()
        if not self.warehouse_ids:
            raise UserError(_("Selectionnez au moins un entrepot."))

        analysis = self.env['reappro.analysis']
        results = analysis.browse()
        avertissements = []
        for warehouse in self.warehouse_ids:
            # `warehouse` : on laisse chaque entrepot decider de sa source.
            source = None if self.source == 'warehouse' else self.source
            lignes = analysis.with_company(self.company_id).run_analysis(
                self.company_id, warehouse, self.date_from, self.date_to, source)
            results |= lignes
            if not lignes:
                # Un entrepot qui ne remonte rien est presque toujours un
                # entrepot pilote sur la mauvaise source. L'analyse aboutit
                # sans erreur : sans ce controle, personne ne le remarque.
                message = analysis.source_diagnostic(
                    self.company_id, warehouse, self.date_from, self.date_to,
                    source)
                if message:
                    avertissements.append(message)

        if self.sync_orderpoint:
            results.filtered(lambda r: not r.excluded)._sync_orderpoint()

        action = self.env['ir.actions.actions']._for_xml_id(
            'reappro_pos.action_reappro_analysis')
        action['domain'] = [('id', 'in', results.ids)]
        action['context'] = {'search_default_group_alert': 1}
        if not avertissements:
            return action
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Source de la demande a verifier"),
                'message': "\n\n".join(avertissements),
                'type': 'warning',
                'sticky': True,
                'next': action,
            },
        }
