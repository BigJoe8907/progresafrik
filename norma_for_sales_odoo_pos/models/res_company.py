# -*- coding: utf-8 -*-
# Part of BrowseInfo. See LICENSE file for full copyright and licensing details.

from email.policy import default
from odoo import models, fields, api, _
from odoo.exceptions import AccessError, UserError, ValidationError

import logging
import requests

_logger = logging.getLogger(__name__)

TEST_URL = "https://developper.impots.bj/sygmef-emcf/api/"
PRODUCTION_URL = "https://sygmef.impots.bj/emcf/api/"

# Delai max d'attente d'une reponse e-MECeF : sans cela un serveur DGI muet
# bloque le worker Odoo (et donc la caisse) pendant plusieurs minutes.
API_TIMEOUT = 15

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
    pos_normalization_active = fields.Boolean(
        string="Normalisation automatique du P.O.S",
        default=True,
        help="Décoché, les commandes P.O.S ne sont plus envoyées à la DGI au moment de "
             "l'encaissement : les paiements continuent d'être enregistrés même si le "
             "serveur e-MECeF est injoignable. Les ventes concernées sont marquées "
             "« À normaliser » et restent normalisables manuellement depuis la liste "
             "des commandes.",
    )
    pos_normalization_auto_paused = fields.Boolean(
        string="Suspendue automatiquement (DGI injoignable)",
        default=False,
        readonly=True,
        copy=False,
        help="Positionné par le système après plusieurs échecs consécutifs de contact "
             "avec e-MECeF. Tant qu'il est actif, les encaissements ne tentent plus "
             "d'appeler la DGI : la caisse ne subit plus le délai d'attente. La tâche "
             "planifiée rétablit la normalisation dès que le serveur répond de nouveau.",
    )
    pos_normalization_paused_since = fields.Datetime(
        string="Suspendue depuis", readonly=True, copy=False)
    pos_normalization_last_error = fields.Char(
        string="Dernier incident e-MECeF", readonly=True, copy=False)
    pos_normalization_failure_count = fields.Integer(
        string="Échecs consécutifs", default=0, readonly=True, copy=False)
    pos_normalization_failure_threshold = fields.Integer(
        string="Seuil de suspension", default=3,
        help="Nombre d'échecs consécutifs de contact avec e-MECeF avant suspension "
             "automatique de la normalisation à l'encaissement.",
    )

    def _pos_normalization_enabled(self):
        """La normalisation doit-elle être tentée à l'encaissement ?"""
        self.ensure_one()
        return self.pos_normalization_active and not self.pos_normalization_auto_paused

    def _ping_normalization_server(self):
        """Teste la disponibilité d'e-MECeF sans jamais lever d'exception.

        Destiné à la tâche planifiée : renvoie simplement True/False.
        """
        self.ensure_one()
        if not self.company_token:
            return False
        url = (TEST_URL if self.company_mode == 'test' else PRODUCTION_URL) + "info/status"
        try:
            response = requests.get(
                url, headers={"Authorization": "Bearer " + self.company_token}, timeout=API_TIMEOUT)
        except requests.exceptions.RequestException as exc:
            _logger.info("e-MECeF toujours injoignable pour %s : %s", self.name, exc)
            return False
        if not response.ok:
            _logger.info("e-MECeF répond %s pour %s : normalisation maintenue en pause.",
                         response.status_code, self.name)
            return False
        return True

    def _register_normalization_failure(self, message):
        """Compte un échec d'infrastructure et suspend au-delà du seuil."""
        for company in self:
            count = company.pos_normalization_failure_count + 1
            vals = {
                'pos_normalization_failure_count': count,
                'pos_normalization_last_error': (message or "")[:255],
            }
            threshold = company.pos_normalization_failure_threshold or 3
            if count >= threshold and not company.pos_normalization_auto_paused:
                vals.update({
                    'pos_normalization_auto_paused': True,
                    'pos_normalization_paused_since': fields.Datetime.now(),
                })
                _logger.error(
                    "Normalisation P.O.S suspendue automatiquement pour %s après %s échecs "
                    "consécutifs. Dernier motif : %s", company.name, count, message)
            company.write(vals)

    def _register_normalization_success(self):
        """Remet le compteur à zéro et lève une éventuelle suspension."""
        for company in self:
            if not (company.pos_normalization_failure_count
                    or company.pos_normalization_auto_paused
                    or company.pos_normalization_last_error):
                continue
            if company.pos_normalization_auto_paused:
                _logger.info("e-MECeF de nouveau joignable : normalisation P.O.S rétablie pour %s.",
                             company.name)
            company.write({
                'pos_normalization_failure_count': 0,
                'pos_normalization_auto_paused': False,
                'pos_normalization_paused_since': False,
                'pos_normalization_last_error': False,
            })

    def action_resume_normalization(self):
        """Bouton : teste e-MECeF et lève la suspension si le serveur répond."""
        self.ensure_one()
        if not self._ping_normalization_server():
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("Serveur toujours indisponible"),
                    'message': _("e-MECeF ne répond pas : la normalisation reste suspendue."),
                    'type': 'danger',
                    'sticky': True,
                }
            }
        self._register_normalization_success()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Normalisation rétablie"),
                'message': _("e-MECeF répond. Les ventes en attente seront reprises par la "
                             "tâche planifiée, ou immédiatement via « Normaliser (DGI) » "
                             "depuis la liste des commandes."),
                'type': 'success',
                'sticky': False,
            }
        }

    @api.constrains('company_gecart', 'company_ecart')
    def _check_values(self):
        if self.company_gecart == True and self.company_ecart <= 0.0:
            raise ValidationError(_("La valeur de l'écart doit être supérieure à 0."))
        
    def check_status(self):
        if self.company_token != "":
            url = "https://developper.impots.bj/sygmef-emcf/api/info/status" if self.company_mode=='test' else "https://sygmef.impots.bj/emcf/api/info/status"
            data = {}
            headers = {"Authorization": "Bearer " + self.company_token}
            try:
                response = requests.get(url, data=data, headers=headers, timeout=API_TIMEOUT).json()
            except requests.exceptions.RequestException as exc:
                return {
                    'type': 'ir.actions.client',
                    'tag': 'display_notification',
                    'target': 'fullscreen',
                    'params': {
                        'title': _('Echec!'),
                        'message': _("Serveur e-MECeF (DGI) injoignable : %s") % exc,
                        'type': 'danger',
                        'sticky': True,
                    }
                }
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
                # Le serveur repond : une suspension automatique n'a plus lieu d'etre.
                self._register_normalization_success()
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
            
