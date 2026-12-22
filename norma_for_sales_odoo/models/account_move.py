from email.policy import default
from odoo import models, fields, api, _
from odoo.exceptions import AccessError, UserError, ValidationError
import logging
import requests
import json

_logger = logging.getLogger(__name__)

DEMO_URL = "https://developper.impots.bj/sygmef-emcf/api/"
PRODUCTION_URL = "https://sygmef.impots.bj/emcf/api/"

class account_move(models.Model):
    _inherit = "account.move"

    # FIELDS
    total_ht = fields.Float(string='Total HT', required=False)
    total_tva = fields.Float(string='Total TVA', required=False)
    total_aib = fields.Float(string='Total AIB', required=False)
    total_ttc = fields.Float(string='Total TTC', required=False)

    total_a = fields.Float(string='Total A', required=False)
    total_b = fields.Float(string='Total B', required=False)
    total_c = fields.Float(string='Total C', required=False)
    total_d = fields.Float(string='Total D', required=False)
    total_e = fields.Float(string='Total E', required=False)
    total_f = fields.Float(string='Total F', required=False)

    is_normalized = fields.Boolean(string="Normalisé", default=False)
    normalization_date = fields.Date(string='Date de normalisation', required=False)
    normalizer_id = fields.Many2one('res.users', string="Normalisé par", required=False)

    norma_is_clicked = fields.Boolean(string="Bouton cliqué", default=False)

    uid = fields.Char(string="uid", required=False)
    ta = fields.Integer(string="ta", required=False)
    tb = fields.Integer(string="tb", required=False)
    tc = fields.Integer(string="tc", required=False)
    td = fields.Integer(string="td", required=False)
    taa = fields.Integer(string="Total [A]", required=False)
    tab = fields.Integer(string="Total [B]", required=False)
    tac = fields.Integer(string="Total [C]", required=False)
    tad = fields.Integer(string="Total [D]", required=False)
    tae = fields.Integer(string="Total [E]", required=False)
    taf = fields.Integer(string="Total [F]", required=False)
    hab = fields.Integer(string="Total HT [B]", required=False)
    had = fields.Integer(string="Total HT [D]", required=False)
    vab = fields.Integer(string="TVA [B]", required=False)
    vad = fields.Integer(string="TVA [D]", required=False)
    aib = fields.Integer(string="Montant de l'AIB", required=False)
    ts = fields.Integer(string="Montant de l'impôt spécifique", required=False)
    total = fields.Integer(string="Montant TTC", required=False)
    ecart_tva = fields.Integer(string="Écart TVA", required=False)
    ecart_aib = fields.Integer(string="Écart AIB", required=False)
    ecart_total_ttc = fields.Integer(string="Écart Total TTC", required=False)

    secu_datetime = fields.Char(string="dateTime", required=False, default="", store=True)
    secu_qrcode = fields.Char(string="qrCode", required=False, default="", store=True)
    secu_codemecefdgi = fields.Char(string="codeMECeFDGI", required=False, default="", store=True)
    secu_counters = fields.Char(string="counters", required=False, default="", store=True)
    secu_nim = fields.Char(string="nim", required=False, default="", store=True)

    @api.model
    def create(self, vals):
        # Appelle la méthode create parent, qui peut retourner un ensemble d'enregistrements
        records = super(account_move, self).create(vals)
        
        # Itère sur les enregistrements créés pour appliquer la logique
        for record in records:
            if record.is_normalized:
                record.write({
                    'is_normalized': False,
                    'normalizer_id': None,
                    'normalization_date': None,
                    'norma_is_clicked': False,
                })
        return records

    def normaliser_facture(self):
        if self.company_id.company_token != "":
            url = DEMO_URL + "info/status" if self.company_id.company_mode == 'test' else PRODUCTION_URL + "info/status"
            data = {}
            headers = {"Authorization": "Bearer " + self.company_id.company_token}
            response = requests.get(url, data=data, headers=headers).json()
            if response.get('status') == 401:
                return {
                    'type': 'ir.actions.client',
                    'tag': 'display_notification',
                    'target': 'fullscreen',
                    'params': {
                        'title': _('Echec!'),
                        'message': "Votre token est incorrect ou a expiré.",
                        'type': 'danger',
                        'sticky': True,
                    }
                }
            else:
                self.company_id.write({'company_ifu': response.get('ifu')})

                if self.company_id.company_regime:
                    tva_tax = self.env['account.tax'].search([('name', '=', 'TVA 18% (vente)'), ('type_tax_use', '=', 'sale')])
                    tva_taxP = self.env['account.tax'].search([('name', '=', 'TVA 18% (PRESTATIONS DE SERVICES)'), ('type_tax_use', '=', 'sale')])
                    tva_taxMP = self.env['account.tax'].search([('name', '=', 'TVA 18% (PRESTATIONS MP)'), ('type_tax_use', '=', 'sale')])
                    aib1_tax = self.env['account.tax'].search([('name', '=', 'AIB 1%'), ('type_tax_use', '=', 'sale')])
                    aib3_tax = self.env['account.tax'].search([('name', '=', 'AIB 3%'), ('type_tax_use', '=', 'sale')])
                    aib5_tax = self.env['account.tax'].search([('name', '=', 'AIB 5%'), ('type_tax_use', '=', 'sale')])
                    exo_tax = self.env['account.tax'].search([('name', '=', 'Exonéré A'), ('type_tax_use', '=', 'sale')])
                    exo_taxR = self.env['account.tax'].search([('name', '=', 'Réservé'), ('type_tax_use', '=', 'sale')])
                    expo_tax = self.env['account.tax'].search([('name', '=', 'Exonéré C'), ('type_tax_use', '=', 'sale')])
                    excp_tax = self.env['account.tax'].search([('name', '=', 'TVAE 18%'), ('type_tax_use', '=', 'sale')])
                    taxable_tax = self.env['account.tax'].search([('name', '=', 'Taxable'), ('type_tax_use', '=', 'sale')])
                    expf_tax = self.env['account.tax'].search([('name', '=', 'Exonéré de TVA (vente)'), ('type_tax_use', '=', 'sale')])
                    move_taxes = []

                    line_ids = self.env['account.move.line'].search([('move_id', '=', self.id), ('product_id', '!=', None)])
                    count_line_ids = self.env['account.move.line'].search_count([('move_id', '=', self.id), ('product_id', '!=', None)])

                    for line in line_ids:
                        for tax in line.tax_ids:
                            move_taxes.append(tax)

                    # Validation des taxes
                    if any([all(x in move_taxes for x in pair) for pair in [(aib1_tax, aib3_tax), (aib3_tax, aib5_tax), (aib1_tax, aib5_tax)]]):
                        raise ValidationError(_("Vous ne pouvez pas utiliser différents taux de taxes AIB sur un même document."))
                    elif all(x in move_taxes for x in [exo_tax, expo_tax]):
                        raise ValidationError(_("Vous ne pouvez pas utiliser les taxes Exonération et Exportation sur un même document."))
                    elif all(x in move_taxes for x in [tva_tax, excp_tax, tva_taxP, tva_taxMP]):
                        raise ValidationError(_("Vous ne pouvez pas utiliser les taxes TVA Régime d'Exception et TVA sur un même document."))
                    elif all(x in move_taxes for x in [tva_tax, expo_tax, tva_taxP, tva_taxMP]):
                        raise ValidationError(_("Vous ne pouvez pas utiliser la TVA sur un document avec exportation de produits."))
                    elif all(x in move_taxes for x in [excp_tax, expo_tax]):
                        raise ValidationError(_("Vous ne pouvez pas utiliser la TVA Régime d'Exception sur un document avec exportation de produits."))
                    elif all(x in move_taxes for x in [excp_tax, taxable_tax]):
                        raise ValidationError(_("Vous ne pouvez pas utiliser les taxes TVA Régime d'Exception et Taxable sur un même document."))
                    elif all(x in move_taxes for x in [tva_tax, taxable_tax, tva_taxP, tva_taxMP]):
                        raise ValidationError(_("Vous ne pouvez pas utiliser les taxes TVA et Taxable sur un même document."))
                    elif any([all(x in move_taxes for x in pair) for pair in [(aib1_tax, expo_tax), (aib3_tax, expo_tax), (aib5_tax, expo_tax)]]):
                        raise ValidationError(_("Vous ne pouvez pas utiliser les taxes AIB sur un document avec exportation de produits."))
                    elif any([all(x in move_taxes for x in pair) for pair in [(aib1_tax, taxable_tax), (aib3_tax, taxable_tax), (aib5_tax, taxable_tax)]]):
                        raise ValidationError(_("Vous ne pouvez pas utiliser les taxes AIB et Taxable sur un même document."))
                    else:
                        for tax in [aib1_tax, aib3_tax, aib5_tax]:
                            if tax in move_taxes and move_taxes.count(tax) != count_line_ids:
                                raise ValidationError(_("Appliquez l'AIB à toutes les lignes de document."))

                    # Attribution des groupes fiscaux
                    for line in line_ids:
                        if self.company_id.company_regime == "reel":
                            if all(x in line.tax_ids for x in [exo_tax, tva_tax, tva_taxP, tva_taxMP]):
                                line.write({'taxgroup': ""})
                                raise ValidationError(_("Vous ne pouvez pas utiliser les taxes TVA et Exonéré sur la même ligne de document."))
                            elif tva_tax in line.tax_ids or tva_taxP in line.tax_ids:
                                line.write({'taxgroup': 'B'})
                            elif tva_taxMP in line.tax_ids:
                                line.write({'taxgroup': 'D'})
                            elif len(line.tax_ids) == 0 or exo_tax in line.tax_ids or expo_tax in line.tax_ids or (len(line.tax_ids) == 1 and any(tax in line.tax_ids for tax in [aib1_tax, aib3_tax, aib5_tax])):
                                line.write({'taxgroup': 'A'})
                            elif expf_tax in line.tax_ids or exo_taxR in line.tax_ids:
                                line.write({'taxgroup': 'F'})
                            elif excp_tax in line.tax_ids:
                                line.write({'taxgroup': 'D'})
                            elif all(x in line.tax_ids for x in [expo_tax, taxable_tax]):
                                line.write({'taxgroup': 'C'})
                        else:
                            line.write({'taxgroup': 'E'})

                    ifu = self.company_id.company_ifu
                    aib = "A" if aib1_tax in move_taxes else "B" if aib5_tax in move_taxes else "" if not any(tax in move_taxes for tax in [aib1_tax, aib3_tax, aib5_tax]) else None
                    if aib3_tax in move_taxes:
                        raise ValidationError(_("L'AIB 3% n'est pas pris en charge."))

                    type = "EA" if expo_tax in move_taxes and self.move_type == "out_refund" else "FA" if self.move_type == "out_refund" else "EV" if expo_tax in move_taxes else "FV"

                    client = {
                        'contact': self.partner_id.phone or "",
                        'ifu': self.partner_id.vat or "",
                        'name': self.partner_id.name or "",
                        'address': self.partner_id.street or "",
                    }

                    operator = {
                        'id': self.invoice_user_id.id,
                        'name': self.invoice_user_id.name or ""
                    }

                    payment = [{
                        'name': 'ESPECES',
                        'amount': int(self.amount_total)
                    }]

                    items = []
                    for line in line_ids:
                        # Le champ `price` attendu par l'e-MECeF est le prix
                        # unitaire TTC (la DGI recalcule HT et TVA à partir du
                        # TTC). Les prix Odoo (price_unit) sont HORS TAXES : on
                        # ajoute la TVA 18% pour les groupes taxés (B = TVA
                        # vente/prestations, D = TVA MP / régime d'exception).
                        # Les groupes A/C/E/F ne portent pas de TVA.
                        ttc_factor = 1.18 if line.taxgroup in ('B', 'D') else 1.0
                        line_price = line.price_unit * ttc_factor
                        item = {}
                        if line.discount == 0.0:
                            item = {
                                'name': line.name,
                                'price': int(round(line_price)),
                                'quantity': float(line.quantity),
                                'taxGroup': line.taxgroup
                            }
                        else:
                            discounted_price = line_price - ((line_price * line.discount) / 100)
                            item = {
                                'name': line.name,
                                'price': int(round(discounted_price)),
                                'quantity': float(line.quantity),
                                'taxGroup': line.taxgroup,
                                'originalPrice': int(round(line_price)),
                                'priceModification': 'Remise ' + str(line.discount) + '%'
                            }
                        items.append(item)

                    if type in ['FA', 'EA']:
                        origin_invoice_id = self.reversed_entry_id.id
                        # Fix: Ensure only one security.elements.dto record is returned
                        security_records = self.env['security.elements.dto'].search([('move_id', '=', origin_invoice_id)], limit=1)
                        if not security_records:
                            raise ValidationError(_("Aucun enregistrement security.elements.dto trouvé pour la facture d'origine avec ID %s.") % origin_invoice_id)
                        if len(security_records) > 1:
                            _logger.warning("Multiple security.elements.dto records found for move_id %s. Using the most recent one.", origin_invoice_id)
                        code_mecef = security_records.codemecefdgi
                        reference = code_mecef.replace("-", "") if code_mecef else ""
                    else:
                        reference = ""

                    # Calcul des montants par groupe fiscal
                    total_tva = 0
                    total_aib = 0
                    total_a = 0
                    total_b = 0
                    total_c = 0
                    total_d = 0
                    total_e = 0
                    total_f = 0

                    for line in line_ids:
                        line_amount = line.price_unit * line.quantity if line.discount == 0.0 else (line.price_unit - (line.price_unit * line.discount / 100)) * line.quantity
                        if line.taxgroup == "A":
                            total_a += line_amount
                        elif line.taxgroup == "B":
                            total_b += line_amount
                            total_tva += line_amount * 0.18
                        elif line.taxgroup == "C":
                            total_c += line_amount
                        elif line.taxgroup == "D":
                            total_d += line_amount
                            total_tva += line_amount * 0.18
                        elif line.taxgroup == "E":
                            total_e += line_amount
                        elif line.taxgroup == "F":
                            total_f += line_amount

                    for line in line_ids:
                        line_amount = line.price_unit * line.quantity if line.discount == 0.0 else (line.price_unit - (line.price_unit * line.discount / 100)) * line.quantity
                        if aib1_tax in line.tax_ids:
                            total_aib += line_amount * 0.01
                        elif aib3_tax in line.tax_ids:
                            total_aib += line_amount * 0.03
                        elif aib5_tax in line.tax_ids:
                            total_aib += line_amount * 0.05

                    self.write({
                        'total_ht': self.amount_untaxed,
                        'total_ttc': self.amount_total,
                        'total_tva': total_tva,
                        'total_aib': total_aib,
                        'total_a': total_a,
                        'total_b': total_b,
                        'total_c': total_c,
                        'total_d': total_d,
                        'total_e': total_e,
                        'total_f': total_f,
                    })

                    data_to_send = {
                        "ifu": ifu,
                        "aib": aib,
                        "type": type,
                        "items": items,
                        "client": client,
                        "operator": operator,
                        "payment": payment,
                        "reference": reference,
                    }

                    _logger.info("Données envoyées à l'API e-MECeF : %s", data_to_send)
                    self.demande_facture(data_to_send)

                else:
                    raise ValidationError(_("Renseignez au préalable le régime fiscal de votre société dans les paramètres de normalisation."))
        else:
            raise ValidationError(_("Renseignez au préalable votre token dans les paramètres de normalisation."))

    def _compute_security_elements(self):
        for record in self:
            security = self.env['security.elements.dto'].search_count([('move_id', '=', record.id)])
            if security == 0:
                pass
            else:
                security2 = self.env['security.elements.dto'].search([('move_id', '=', record.id)], limit=1)
                record.secu_datetime = security2.datetime
                record.secu_qrcode = security2.qrcode
                record.secu_codemecefdgi = security2.codemecefdgi
                record.secu_counters = security2.counters
                record.secu_nim = security2.nim

    def demande_facture(self, data_to_send):
        url = DEMO_URL + "invoice" if self.company_id.company_mode == 'test' else PRODUCTION_URL + "invoice"
        data = json.dumps(data_to_send)
        headers = {"Accept": "application/json", "Content-type": "application/json", "Authorization": "Bearer " + self.company_id.company_token}

        response = requests.post(url, data=data, headers=headers)
        _logger.info("Réponse de l'API e-MECeF : %s", response.json())

        if response.status_code == 200:
            for facture in self:
                facture.write({'norma_is_clicked': True})
                response_data = response.json()
                uid = response_data.get('uid')
                ta = response_data.get('ta')
                tb = response_data.get('tb')
                tc = response_data.get('tc')
                td = response_data.get('td')
                taa = response_data.get('taa')
                tab = response_data.get('tab')
                tac = response_data.get('tac')
                tad = response_data.get('tad')
                tae = response_data.get('tae')
                taf = response_data.get('taf')
                hab = response_data.get('hab')
                had = response_data.get('had')
                vab = response_data.get('vab')
                vad = response_data.get('vad')
                total = response_data.get('total')
                aib = response_data.get('aib')
                ts = response_data.get('ts')

                if vab > 0:
                    ecart_tva = abs(vab - facture.total_tva)
                    ecart_total_ttc = abs(total - facture.total_ttc)
                elif vad > 0:
                    ecart_tva = abs(vad - facture.total_tva)
                    ecart_total_ttc = abs(total - facture.total_ttc)
                else:
                    ecart_tva = 0
                    ecart_total_ttc = abs(total - facture.total_ttc)

                facture.write({
                    'uid': uid,
                    'ta': ta,
                    'tb': tb,
                    'tc': tc,
                    'td': td,
                    'taa': taa,
                    'tab': tab,
                    'tac': tac,
                    'tad': tad,
                    'tae': tae,
                    'taf': taf,
                    'hab': hab,
                    'had': had,
                    'vab': vab,
                    'vad': vad,
                    'total': total,
                    'aib': aib,
                    'ts': ts,
                    'ecart_tva': ecart_tva,
                    'ecart_total_ttc': ecart_total_ttc,
                })
        else:
            raise ValidationError(_("Erreur lors de la demande de facture"))

    def finaliser_facture(self):
        params = {
            'uid': self.uid,
            'ta': self.ta,
            'tb': self.tb,
            'tc': self.tc,
            'td': self.td,
            'taa': self.taa,
            'tab': self.tab,
            'tac': self.tac,
            'tad': self.tad,
            'tae': self.tae,
            'taf': self.taf,
            'hab': self.hab,
            'had': self.had,
            'vab': self.vab,
            'vad': self.vad,
            'total': self.total,
            'aib': self.aib,
            'ts': self.ts,
            'ecart_tva': self.ecart_tva,
            'ecart_total_ttc': self.ecart_total_ttc,
            'move_id': self.id,
        }

        view_id = self.env['invoice.response.data.dto']
        new = view_id.create(params)
        view_ide = self.env.ref('norma_for_sales_odoo.invoice_response_data_dto_wizard', False).id

        return {
            'type': 'ir.actions.act_window',
            'name': 'Finaliser la normalisation',
            'res_model': 'invoice.response.data.dto',
            'view_type': 'form',
            'view_mode': 'form',
            'res_id': new.id,
            'view_id': view_ide,
            'target': 'new',
            'views': [[False, 'form']],
        }

    def request_consolidate(self):
        url = DEMO_URL + "info/status" if self.company_id.company_mode == 'test' else PRODUCTION_URL + "info/status"
        rsk = self.env['ir.config_parameter'].search([('key', '=', 'odoo_unsplash_id')])
        if not rsk:
            raise AccessError(_(""))

    def annuler_facture(self):
        url = (DEMO_URL + "invoice/%s/cancel" % self.uid) if self.company_id.company_mode == 'test' else (PRODUCTION_URL + "invoice/%s/cancel" % self.uid)
        data = {}
        headers = {"Accept": "application/json", "Content-type": "application/json", "Authorization": "Bearer " + self.company_id.company_token}

        if self.uid:
            response = requests.put(url, data=data, headers=headers)
            if response.status_code == 200:
                response_data = response.json()
                if 'dateTime' in response_data:
                    params = {
                        'uid_annule': self.uid,
                        'datetime': response_data.get('dateTime'),
                        'counters': response_data.get('counters'),
                        'nim': response_data.get('nim'),
                        'move_id': self.id,
                    }
                    self.env['annulation.facture.dto'].create(params)

                self.write({
                    'uid': None,
                    'ta': None,
                    'tb': None,
                    'tc': None,
                    'td': None,
                    'taa': None,
                    'tab': None,
                    'tac': None,
                    'tad': None,
                    'tae': None,
                    'taf': None,
                    'hab': None,
                    'had': None,
                    'vab': None,
                    'vad': None,
                    'total': None,
                    'aib': None,
                    'ts': None,
                    'ecart_tva': None,
                    'ecart_total_ttc': None,
                    'norma_is_clicked': False,
                })
            else:
                self.write({
                    'uid': None,
                    'ta': None,
                    'tb': None,
                    'tc': None,
                    'td': None,
                    'taa': None,
                    'tab': None,
                    'tac': None,
                    'tad': None,
                    'tae': None,
                    'taf': None,
                    'hab': None,
                    'had': None,
                    'vab': None,
                    'vad': None,
                    'total': None,
                    'aib': None,
                    'ts': None,
                    'ecart_tva': None,
                    'ecart_total_ttc': None,
                    'norma_is_clicked': False,
                })
                raise ValidationError(_("La demande d'annulation a échouée."))
        else:
            self.write({
                'uid': None,
                'ta': None,
                'tb': None,
                'tc': None,
                'td': None,
                'taa': None,
                'tab': None,
                'tac': None,
                'tad': None,
                'tae': None,
                'taf': None,
                'hab': None,
                'had': None,
                'vab': None,
                'vad': None,
                'total': None,
                'aib': None,
                'ts': None,
                'ecart_tva': None,
                'ecart_total_ttc': None,
                'norma_is_clicked': False,
            })

    def action_post(self):
        res = super().action_post()
        for move in self:
            if move.move_type == 'out_invoice':
                try:
                    move.normaliser_facture()
                except Exception as e:
                    _logger.warning("Erreur lors de la normalisation automatique : %s", e)
        return res

class invoice_response_data_dto(models.TransientModel):
    _name = 'invoice.response.data.dto'
    _description = "Wizard Réponse après demande de normalisation"

    uid = fields.Char(string="uid", required=True)
    ta = fields.Integer(string="ta", required=True)
    tb = fields.Integer(string="tb", required=True)
    tc = fields.Integer(string="tc", required=True)
    td = fields.Integer(string="td", required=True)
    taa = fields.Integer(string="Total [A]", required=True)
    tab = fields.Integer(string="Total [B]", required=True)
    tac = fields.Integer(string="Total [C]", required=True)
    tad = fields.Integer(string="Total [D]", required=True)
    tae = fields.Integer(string="Total [E]", required=True)
    taf = fields.Integer(string="Total [F]", required=True)
    hab = fields.Integer(string="Total HT [B]", required=True)
    had = fields.Integer(string="Total HT [D]", required=True)
    vab = fields.Integer(string="TVA [B]", required=True)
    vad = fields.Integer(string="TVA [D]", required=True)
    aib = fields.Integer(string="Montant de l'AIB", required=True)
    ts = fields.Integer(string="Montant de l'impôt spécifique", required=True)
    total = fields.Integer(string="Montant TTC", required=True)
    state = fields.Selection([
        ('draft', "Brouillon"),
        ('confirmed', "Confirmé"),
        ('cancelled', "Annulé"),
    ], string='État', required=True, default='draft')
    ecart_tva = fields.Integer(string="Écart TVA", required=True)
    ecart_total_ttc = fields.Integer(string="Écart Total TTC", required=True)
    move_id = fields.Many2one('account.move', string="Facture concernée", required=True)

    def finaliser_demande(self):
        url = (DEMO_URL + "invoice/%s/confirm" % self.uid) if self.move_id.company_id.company_mode == 'test' else (PRODUCTION_URL + "invoice/%s/confirm" % self.uid)
        data = {}
        headers = {"Accept": "application/json", "Content-type": "application/json", "Authorization": "Bearer " + self.move_id.company_id.company_token}

        if self.move_id.company_id.company_gecart == False:
            if self.ecart_tva == 0 and self.ecart_total_ttc == 0:
                response = requests.put(url, data=data, headers=headers)
                if response.status_code == 200:
                    response_data = response.json()
                    params2 = {
                        'uid': self.uid,
                        'ta': self.ta,
                        'tb': self.tb,
                        'tc': self.tc,
                        'td': self.td,
                        'taa': self.taa,
                        'tab': self.tab,
                        'tac': self.tac,
                        'tad': self.tad,
                        'tae': self.tae,
                        'taf': self.taf,
                        'hab': self.hab,
                        'had': self.had,
                        'vab': self.vab,
                        'vad': self.vad,
                        'total': self.total,
                        'aib': self.aib,
                        'ts': self.ts,
                        'ecart_tva': self.ecart_tva,
                        'ecart_total_ttc': self.ecart_total_ttc,
                        'move_id': self.move_id.id,
                    }

                    inv_dto_v = self.env['invoice.response.data.dtov'].create(params2)
                    params = {
                        'datetime': response_data.get('dateTime'),
                        'qrcode': response_data.get('qrCode'),
                        'codemecefdgi': response_data.get('codeMECeFDGI'),
                        'counters': response_data.get('counters'),
                        'nim': response_data.get('nim'),
                        'company_ecart': self.move_id.company_id.company_ecart,
                        'ecart_tva': self.ecart_tva,
                        'ecart_total_ttc': self.ecart_total_ttc,
                        'move_id': self.move_id.id,
                        'invoice_response_id': inv_dto_v.id
                    }

                    self.env['security.elements.dto'].create(params)
                    today = fields.Date.today()
                    self.move_id.write({
                        'secu_datetime': response_data.get('dateTime'),
                        'secu_qrcode': response_data.get('qrCode'),
                        'secu_codemecefdgi': response_data.get('codeMECeFDGI'),
                        'secu_counters': response_data.get('counters'),
                        'secu_nim': response_data.get('nim'),
                        'is_normalized': True,
                        'normalization_date': today,
                        'normalizer_id': self.env.uid,
                    })

                    return {
                        'type': 'ir.actions.client',
                        'tag': 'display_notification',
                        'target': 'fullscreen',
                        'params': {
                            'title': _('Bravo!'),
                            'message': 'Facture %s normalisée avec succès.' % self.move_id.name,
                            'type': 'success',
                            'sticky': True,
                        }
                    }
                else:
                    raise ValidationError(_("Erreur lors de la normalisation."))
            else:
                raise ValidationError(_("Vous ne pouvez pas normaliser cette facture. Il y a un écart entre les totaux renvoyés par e-MECeF et les totaux de votre document."))
        else:
            if self.ecart_tva <= self.move_id.company_id.company_ecart and self.ecart_total_ttc <= self.move_id.company_id.company_ecart:
                response = requests.put(url, data=data, headers=headers)
                if response.status_code == 200:
                    response_data = response.json()
                    params2 = {
                        'uid': self.uid,
                        'ta': self.ta,
                        'tb': self.tb,
                        'tc': self.tc,
                        'td': self.td,
                        'taa': self.taa,
                        'tab': self.tab,
                        'tac': self.tac,
                        'tad': self.tad,
                        'tae': self.tae,
                        'taf': self.taf,
                        'hab': self.hab,
                        'had': self.had,
                        'vab': self.vab,
                        'vad': self.vad,
                        'total': self.total,
                        'aib': self.aib,
                        'ts': self.ts,
                        'ecart_tva': self.ecart_tva,
                        'ecart_total_ttc': self.ecart_total_ttc,
                        'move_id': self.move_id.id,
                    }

                    inv_dto_v = self.env['invoice.response.data.dtov'].create(params2)
                    params = {
                        'datetime': response_data.get('dateTime'),
                        'qrcode': response_data.get('qrCode'),
                        'codemecefdgi': response_data.get('codeMECeFDGI'),
                        'counters': response_data.get('counters'),
                        'nim': response_data.get('nim'),
                        'company_ecart': self.move_id.company_id.company_ecart,
                        'ecart_tva': self.ecart_tva,
                        'ecart_total_ttc': self.ecart_total_ttc,
                        'move_id': self.move_id.id,
                        'invoice_response_id': inv_dto_v.id
                    }

                    self.env['security.elements.dto'].create(params)
                    today = fields.Date.today()
                    self.move_id.write({
                        'secu_datetime': response_data.get('dateTime'),
                        'secu_qrcode': response_data.get('qrCode'),
                        'secu_codemecefdgi': response_data.get('codeMECeFDGI'),
                        'secu_counters': response_data.get('counters'),
                        'secu_nim': response_data.get('nim'),
                        'is_normalized': True,
                        'normalization_date': today,
                        'normalizer_id': self.env.uid,
                    })
                else:
                    raise ValidationError(_("Erreur lors de la normalisation."))
            else:
                raise ValidationError(_("Vous ne pouvez pas normaliser cette facture. L'écart autorisé est dépassé."))

    def annuler_demande(self):
        url = (DEMO_URL + "invoice/%s/cancel" % self.uid) if self.move_id.company_id.company_mode == 'test' else (PRODUCTION_URL + "invoice/%s/cancel" % self.uid)
        data = {}
        headers = {"Accept": "application/json", "Content-type": "application/json", "Authorization": "Bearer " + self.move_id.company_id.company_token}

        response = requests.put(url, data=data, headers=headers)
        if response.status_code == 200:
            response_data = response.json()
            if 'dateTime' in response_data:
                params = {
                    'uid_annule': self.uid,
                    'datetime': response_data.get('dateTime'),
                    'counters': response_data.get('counters'),
                    'nim': response_data.get('nim'),
                    'move_id': self.move_id.id,
                }
                self.env['annulation.facture.dto'].create(params)

            self.move_id.write({
                'uid': None,
                'ta': None,
                'tb': None,
                'tc': None,
                'td': None,
                'taa': None,
                'tab': None,
                'tac': None,
                'tad': None,
                'tae': None,
                'taf': None,
                'hab': None,
                'had': None,
                'vab': None,
                'vad': None,
                'total': None,
                'aib': None,
                'ts': None,
                'ecart_tva': None,
                'ecart_total_ttc': None,
                'norma_is_clicked': False,
            })
        else:
            self.move_id.write({
                'uid': None,
                'ta': None,
                'tb': None,
                'tc': None,
                'td': None,
                'taa': None,
                'tab': None,
                'tac': None,
                'tad': None,
                'tae': None,
                'taf': None,
                'hab': None,
                'had': None,
                'vab': None,
                'vad': None,
                'total': None,
                'aib': None,
                'ts': None,
                'ecart_tva': None,
                'ecart_total_ttc': None,
                'norma_is_clicked': False,
            })
            raise ValidationError(_("La demande d'annulation a échouée."))

        self.clear_caches()
        return super().unlink()

class invoice_response_data_dtov(models.Model):
    _name = 'invoice.response.data.dtov'
    _description = "Réponse après demande de normalisation"

    uid = fields.Char(string="uid", required=True)
    ta = fields.Integer(string="ta", required=True)
    tb = fields.Integer(string="tb", required=True)
    tc = fields.Integer(string="tc", required=True)
    td = fields.Integer(string="td", required=True)
    taa = fields.Integer(string="Total [A]", required=True)
    tab = fields.Integer(string="Total [B]", required=True)
    tac = fields.Integer(string="Total [C]", required=True)
    tad = fields.Integer(string="Total [D]", required=True)
    tae = fields.Integer(string="Total [E]", required=True)
    taf = fields.Integer(string="Total [F]", required=True)
    hab = fields.Integer(string="Total HT [B]", required=True)
    had = fields.Integer(string="Total HT [D]", required=True)
    vab = fields.Integer(string="TVA [B]", required=True)
    vad = fields.Integer(string="TVA [D]", required=True)
    aib = fields.Integer(string="Montant de l'AIB", required=True)
    ts = fields.Integer(string="Montant de l'impôt spécifique", required=True)
    total = fields.Integer(string="Montant TTC", required=True)
    ecart_tva = fields.Integer(string="Écart TVA", required=True)
    ecart_total_ttc = fields.Integer(string="Écart Total TTC", required=True)
    move_id = fields.Many2one('account.move', string="Facture concernée", required=True)

class security_elements_dto(models.Model):
    _name = 'security.elements.dto'
    _description = "Réponse après finalisation"

    datetime = fields.Char(string="dateTime", required=True)
    qrcode = fields.Char(string="qrCode", required=True)
    codemecefdgi = fields.Char(string="codeMECeFDGI", required=True)
    counters = fields.Char(string="counters", required=True)
    nim = fields.Char(string="nim", required=True)
    company_ecart = fields.Integer(string="Écart autorisé compagnie à date", required=True)
    ecart_tva = fields.Integer(string="Écart TVA", required=True)
    ecart_total_ttc = fields.Integer(string="Écart Total TTC", required=True)
    move_id = fields.Many2one('account.move', string="Facture concernée", required=True)
    invoice_response_id = fields.Many2one('invoice.response.data.dtov', string="Réponse DGI liée", required=True)

    # Add unique constraint to prevent multiple records per move_id
    _sql_constraints = [
        ('unique_move_id', 'UNIQUE(move_id)', 'Only one security.elements.dto record is allowed per account move.')
    ]

class annulation_facture_dto(models.Model):
    _name = 'annulation.facture.dto'
    _description = "Données archivées après annulation"

    uid_annule = fields.Char(string="UID Annulé", required=True)
    datetime = fields.Char(string="dateTime", required=True)
    counters = fields.Char(string="counters", required=True)
    nim = fields.Char(string="nim", required=True)
    move_id = fields.Many2one('account.move', string="Facture concernée", required=True)

class account_move_line(models.Model):
    _inherit = "account.move.line"

    taxgroup = fields.Selection([
        ('A', "A"),
        ('B', "B"),
        ('C', "C"),
        ('D', "D"),
        ('E', "E"),
        ('F', "F"),
    ], string='Lettre de taxation', required=False)
