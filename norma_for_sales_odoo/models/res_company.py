# -*- coding: utf-8 -*-
# Part of BrowseInfo. See LICENSE file for full copyright and licensing details.

from email.policy import default
from odoo import models, fields, api, _
from odoo.exceptions import AccessError, UserError, ValidationError

import requests

TEST_URL = "https://developper.impots.bj/sygmef-emcf/api/"
PRODUCTION_URL = "https://sygmef.impots.bj/emcf/api/"

class res_company(models.Model):
    _inherit = "res.company"

    company_ifu = fields.Char("Numéro IFU", required=False, default="", readonly=False)   
    company_rccm = fields.Char("Régistre de Commerce", required=False, default="", readonly=False) 
    company_regime = fields.Selection([
        ('tps', "TPS"),
        ('reel', "REEL"),
    ], string='Régime de la société', readonly=False, default='', required=False)
    company_token = fields.Text("Jeton (Token e-MECef)", required=False, default="", readonly=False)
    company_gecart = fields.Boolean(string="Autoriser la gestion des écarts", required=False, default=False)
    company_ecart = fields.Float('Ecart autorisé', default=0)
    company_mode = fields.Selection([
        ('test', "TEST"),
        ('prod', "PRODUCTION"),
    ], string='Mode', readonly=False, default='test', required=True)

    @api.constrains('company_gecart', 'company_ecart')
    def _check_values(self):
        if self.company_gecart == True and self.company_ecart <= 0.0:
            raise ValidationError(_("La valeur de l'écart doit être supérieure à 0."))
        
    def check_status(self):
        if self.company_token != "":
            url = "https://developper.impots.bj/sygmef-emcf/api/info/status" if self.company_mode=='test' else "https://sygmef.impots.bj/emcf/api/info/status"
            data = {}
            headers = {"Authorization": "Bearer " + self.company_token}
            response = requests.get(url, data=data, headers=headers).json()
            if(response.get('status')==401):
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
                self.update({'company_ifu':response.get('ifu')})
                return {
                    'type': 'ir.actions.client',
                    'tag': 'display_notification',
                    'target': 'fullscreen',
                    'params': {
                        'title': _('Succès! Tout semble correct.'),
                        'message': "Statut:%s | Version:%s | Ifu: %s | Nim: %s | Validité Token: %s | Date Serveur: %s." % 
                        (response.get('status'), response.get('version'), response.get('ifu'), response.get('nim'), response.get('tokenValid'),
                        response.get('serverDateTime')),
                        'type': 'success',
                        'sticky': True, 
                    }
                }
        else:
            raise ValidationError(_("Renseignez au préalable votre token."))
            
