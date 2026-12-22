from odoo import api, fields, models, exceptions, _
import requests
import json
import logging

_logger = logging.getLogger(__name__)

DEMO_URL = "https://developper.impots.bj/sygmef-emcf/api/"
PRODUCTION_URL = "https://sygmef.impots.bj/emcf/api/"

class SaleOrder(models.Model):
    _inherit = "sale.order"

    def action_confirm(self):
        res = super(SaleOrder, self.with_context(default_immediate_transfer=True)).action_confirm()
        for order in self:
            warehouse = order.warehouse_id
            if warehouse.is_delivery_set_to_done and order.picking_ids: 
                for picking in order.picking_ids:
                    if picking.state == 'cancel':
                        continue
                    for move in picking.move_ids:
                        move.quantity = move.product_qty
                    picking._autoconfirm_picking()
                    picking.button_validate()
                    for move_line in picking.move_ids_without_package:
                        move_line.quantity = move_line.product_uom_qty
                    
                    for mv_line in picking.move_ids.mapped('move_line_ids'):
                        mv_line.quantity = mv_line.quantity_product_uom

                    picking._action_done()

            if warehouse.create_invoice and not order.invoice_ids:
                order._create_invoices()
            if warehouse.validate_invoice and order.invoice_ids:
                for invoice in order.invoice_ids:
                    invoice.action_post()
                    # Automatisation complète de la normalisation
                    try:
                        # Étape 1 : Normaliser la facture
                        invoice.normaliser_facture()
                        # Étape 2 : Finaliser la normalisation automatiquement
                        if invoice.norma_is_clicked:  # Vérifier que la normalisation initiale a réussi
                            # Préparer les données pour la finalisation
                            params = {
                                'uid': invoice.uid,
                                'ta': invoice.ta,
                                'tb': invoice.tb,
                                'tc': invoice.tc,
                                'td': invoice.td,
                                'taa': invoice.taa,
                                'tab': invoice.tab,
                                'tac': invoice.tac,
                                'tad': invoice.tad,
                                'tae': invoice.tae,
                                'taf': invoice.taf,
                                'hab': invoice.hab,
                                'had': invoice.had,
                                'vab': invoice.vab,
                                'vad': invoice.vad,
                                'total': invoice.total,
                                'aib': invoice.aib,
                                'ts': invoice.ts,
                                'ecart_tva': invoice.ecart_tva,
                                'ecart_total_ttc': invoice.ecart_total_ttc,
                                'move_id': invoice.id,
                            }
                            # Vérifier les écarts si la gestion des écarts est activée
                            if invoice.company_id.company_gecart:
                                if invoice.ecart_tva > invoice.company_id.company_ecart or invoice.ecart_total_ttc > invoice.company_id.company_ecart:
                                    raise exceptions.ValidationError(
                                        _("Écart dépassé pour la facture %s. Écart TVA: %s, Écart TTC: %s, Écart autorisé: %s") % 
                                        (invoice.name, invoice.ecart_tva, invoice.ecart_total_ttc, invoice.company_id.company_ecart)
                                    )
                            elif invoice.ecart_tva != 0 or invoice.ecart_total_ttc != 0:
                                raise exceptions.ValidationError(
                                    _("Écart détecté pour la facture %s. Écart TVA: %s, Écart TTC: %s") % 
                                    (invoice.name, invoice.ecart_tva, invoice.ecart_total_ttc)
                                )
                            # Envoyer la requête de confirmation à l'API e-MECeF
                            url = (DEMO_URL + "invoice/%s/confirm" % invoice.uid) if invoice.company_id.company_mode == 'test' else (PRODUCTION_URL + "invoice/%s/confirm" % invoice.uid)
                            headers = {
                                "Accept": "application/json",
                                "Content-type": "application/json",
                                "Authorization": "Bearer " + invoice.company_id.company_token
                            }
                            response = requests.put(url, data=json.dumps({}), headers=headers)
                            if response.status_code == 200:
                                response_data = response.json()
                                # Enregistrer les données de réponse
                                params2 = {
                                    'uid': invoice.uid,
                                    'ta': invoice.ta,
                                    'tb': invoice.tb,
                                    'tc': invoice.tc,
                                    'td': invoice.td,
                                    'taa': invoice.taa,
                                    'tab': invoice.tab,
                                    'tac': invoice.tac,
                                    'tad': invoice.tad,
                                    'tae': invoice.tae,
                                    'taf': invoice.taf,
                                    'hab': invoice.hab,
                                    'had': invoice.had,
                                    'vab': invoice.vab,
                                    'vad': invoice.vad,
                                    'total': invoice.total,
                                    'aib': invoice.aib,
                                    'ts': invoice.ts,
                                    'ecart_tva': invoice.ecart_tva,
                                    'ecart_total_ttc': invoice.ecart_total_ttc,
                                    'move_id': invoice.id,
                                }
                                self.env['invoice.response.data.dtov'].create(params2)
                                params_security = {
                                    'datetime': response_data.get('dateTime'),
                                    'qrcode': response_data.get('qrCode'),
                                    'codemecefdgi': response_data.get('codeMECeFDGI'),
                                    'counters': response_data.get('counters'),
                                    'nim': response_data.get('nim'),
                                    'company_ecart': invoice.company_id.company_ecart,
                                    'ecart_tva': invoice.ecart_tva,
                                    'ecart_total_ttc': invoice.ecart_total_ttc,
                                    'move_id': invoice.id,
                                    'invoice_response_id': self.env['invoice.response.data.dtov'].search([('move_id', '=', invoice.id)], limit=1).id,
                                }
                                self.env['security.elements.dto'].create(params_security)
                                # Mettre à jour la facture
                                invoice.write({
                                    'secu_datetime': response_data.get('dateTime'),
                                    'secu_qrcode': response_data.get('qrCode'),
                                    'secu_codemecefdgi': response_data.get('codeMECeFDGI'),
                                    'secu_counters': response_data.get('counters'),
                                    'secu_nim': response_data.get('nim'),
                                    'is_normalized': True,
                                    'normalization_date': fields.Date.today(),
                                    'normalizer_id': self.env.uid,
                                })
                                # Ajouter un message dans le chatter de la commande de vente
                                order.message_post(
                                    body=_("La facture %s a été normalisée avec succès.") % invoice.name,
                                    message_type='notification',
                                    subtype_id=self.env.ref('mail.mt_note').id
                                )
                                # Ajouter un message dans le chatter de la facture client
                                invoice.message_post(
                                    body=_("Facture normalisée avec succès le %s (Code MECeFDGI: %s).") % 
                                         (invoice.normalization_date, invoice.secu_codemecefdgi),
                                    message_type='notification',
                                    subtype_id=self.env.ref('mail.mt_note').id
                                )
                                _logger.info("Facture %s normalisée avec succès.", invoice.name)
                            else:
                                raise exceptions.ValidationError(_("Erreur lors de la confirmation de la normalisation pour la facture %s.") % invoice.name)
                        else:
                            raise exceptions.ValidationError(_("Échec de la normalisation initiale pour la facture %s.") % invoice.name)
                    except Exception as e:
                        _logger.warning("Erreur lors de la normalisation de la facture %s: %s", invoice.name, str(e))
                        self.env['ir.logging'].create({
                            'name': 'Normalisation Error',
                            'type': 'server',
                            'dbname': self.env.cr.dbname,
                            'level': 'WARNING',
                            'message': f"Erreur lors de la normalisation de la facture {invoice.name}: {str(e)}",
                            'path': 'sale.order',
                            'func': 'action_confirm',
                            'line': '1',
                        })

        return res