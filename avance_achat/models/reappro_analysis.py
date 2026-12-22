# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError

# Etats dans lesquels une avance est encore « vivante » : inutile de
# redemander un article qui y figure deja.
OPEN_STATES = ('draft', 'to_approve', 'approved', 'received')


class ReapproAnalysis(models.Model):
    _inherit = 'reappro.analysis'

    def action_create_avance_achat(self):
        """Transforme une selection de lignes de reapprovisionnement en
        demande d'achat direct.

        Une demande par entrepot : c'est ce decoupage qui determine la
        reception generee a l'autorisation. Rien n'est soumis : le demandeur
        relit les quantites, precise le motif du recours au circuit direct,
        puis soumet.
        """
        candidates = self.filtered(
            lambda r: not r.excluded and r.qty_to_order > 0)
        if not candidates:
            raise UserError(_(
                "Aucune des lignes selectionnees n'a de quantite a "
                "commander.\n\n"
                "Verifiez que le stock disponible est a jour : le bouton "
                "Actualiser le stock le rafraichit sans relancer l'analyse."))

        # Un article deja porte par une demande en cours n'est pas redemande :
        # sans ce garde-fou, un second clic double la demande.
        pending = set(self.env['avance.achat.line'].sudo().search([
            ('product_id', 'in', candidates.product_id.ids),
            ('avance_id.state', 'in', OPEN_STATES),
        ]).product_id.ids)
        already = candidates.filtered(lambda r: r.product_id.id in pending)
        to_request = candidates - already

        if not to_request:
            raise UserError(_(
                "Tous les articles selectionnes figurent deja sur une avance "
                "en cours.\n\n"
                "Consultez Avances achats > Toutes les avances avant d'en "
                "creer une nouvelle."))

        grouped = {}
        for rec in to_request:
            grouped.setdefault(
                (rec.company_id, rec.warehouse_id), []).append(rec)

        Avance = self.env['avance.achat']
        avances = Avance.browse()
        today = fields.Date.to_string(fields.Date.context_today(self))

        for (company, warehouse), records in grouped.items():
            lines = []
            for rec in records:
                price = rec.seller_price or rec.product_id.standard_price or 0.0
                lines.append((0, 0, {
                    'product_id': rec.product_id.id,
                    'name': rec.product_id.display_name,
                    'quantity': rec.qty_to_order,
                    'product_uom_id': rec.product_id.uom_id.id,
                    'price_unit': price,
                    'partner_id': rec.seller_id.id or False,
                }))
            avances |= Avance.create({
                'requester_id': self.env.uid,
                'company_id': company.id,
                'warehouse_id': warehouse.id,
                'destination_partner_id': warehouse._avance_destination().id,
                'reason': 'indisponibilite',
                'reason_note': _(
                    "Besoin issu du reapprovisionnement pilote pour "
                    "l'entrepot %(w)s. Preciser pourquoi cet "
                    "approvisionnement ne peut pas passer par une commande "
                    "fournisseur.", w=warehouse.display_name),
                'origin': _("Reapprovisionnement pilote du %(d)s - %(w)s",
                            d=today, w=warehouse.display_name),
                'line_ids': lines,
            })

        if already:
            avances[0].message_post(body=_(
                "%(k)s article(s) ecarte(s) lors de la creation, deja portes "
                "par une demande en cours : %(l)s",
                k=len(already),
                l=", ".join(already.mapped('product_id.display_name')[:10])))

        action = self.env['ir.actions.actions']._for_xml_id(
            'avance_achat.action_avance_achat')
        action['context'] = {}
        if len(avances) == 1:
            action['views'] = [(False, 'form')]
            action['view_mode'] = 'form'
            action['res_id'] = avances.id
        else:
            action['domain'] = [('id', 'in', avances.ids)]
        return action
