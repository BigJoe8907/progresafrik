# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError
import requests
import logging
import qrcode
import io
from base64 import b64encode
import json

_logger = logging.getLogger(__name__)

DEMO_URL = "https://developper.impots.bj/sygmef-emcf/api/"
PRODUCTION_URL = "https://sygmef.impots.bj/emcf/api/"

# Delai max d'attente d'une reponse e-MECeF. Sans timeout, une coupure reseau
# laisse le worker Odoo bloque sur le POST et fige l'encaissement en caisse.
API_TIMEOUT = 15


class NormalizationUnavailable(ValidationError):
    """Serveur e-MECeF injoignable ou hors service.

    Distinguee d'un refus metier (AIB incoherent, reference manquante...) :
    seule cette famille d'erreurs alimente le disjoncteur, car reessayer a
    chaque encaissement pendant une coupure ne fait que ralentir la caisse.
    """


class PosOrder(models.Model):
    _inherit = "pos.order"

    is_normalized = fields.Boolean(string="Normalisé", default=False)
    normalization_status = fields.Selection([
        ('to_normalize', "À normaliser"),
        ('normalized', "Normalisée"),
        ('disabled', "Normalisation désactivée"),
    ], string="Statut normalisation", default='to_normalize', copy=False, index=True)
    normalization_error = fields.Text(string="Dernière erreur de normalisation", readonly=True, copy=False)
    normalization_date = fields.Date(string="Date de normalisation")
    normalizer_id = fields.Many2one('res.users', string="Normalisé par")
    secu_datetime = fields.Char(string="DateTime", default="")
    secu_qrcode = fields.Char(string="QR Code", default="")
    secu_codemecefdgi = fields.Char(string="Code MECeFDGI", default="")
    secu_counters = fields.Char(string="Counters", default="")
    secu_nim = fields.Char(string="NIM", default="")
    qr_code_image = fields.Binary(string="QR Code Image", attachment=True)
    invoice_type = fields.Char(string="Type de facture", default="FV", readonly=True)

    def _get_invoice_type(self):
        """Type de document e-MECeF : FA pour un avoir/remboursement, FV sinon."""
        self.ensure_one()
        return 'FA' if self.amount_total < 0 or self.refunded_order_id else 'FV'

    def action_pos_order_paid(self):
        res = super(PosOrder, self).action_pos_order_paid()
        for order in self:
            if order.is_normalized or order.name == '/':
                continue
            if not order.company_id.pos_normalization_active:
                # Interrupteur societe decoche : on encaisse sans appeler la DGI.
                _logger.info("Normalisation désactivée pour la société %s, ordre %s encaissé sans envoi DGI.",
                             order.company_id.name, order.name)
                order.write({
                    'normalization_status': 'disabled',
                    'normalization_error': False,
                })
                continue
            if order.company_id.pos_normalization_auto_paused:
                # Disjoncteur ouvert : inutile d'attendre le timeout a chaque vente.
                order.write({
                    'normalization_status': 'to_normalize',
                    'normalization_error': _("Serveur e-MECeF indisponible : normalisation "
                                             "suspendue automatiquement, reprise dès le retour "
                                             "de la DGI."),
                })
                continue
            type_facture = order._get_invoice_type()
            _logger.info("Normalisation triggerée pour ordre %s (montant: %s) avec type: %s",
                         order.name, order.amount_total, type_facture)
            order._try_normalize_pos_order(type_facture=type_facture)
        return res

    def _try_normalize_pos_order(self, type_facture='FV'):
        """Normalise sans jamais interrompre l'encaissement.

        Toute erreur (DGI injoignable, token expiré, refus e-MECeF) est piégée :
        la commande est enregistrée et marquée « À normaliser » avec le motif,
        pour être renvoyée plus tard depuis la liste des commandes.
        """
        self.ensure_one()
        try:
            # Le paiement deja enregistre est pousse en base avant le savepoint :
            # seules les ecritures de la normalisation seront annulees en cas d'echec.
            self.env.flush_all()
            with self.env.cr.savepoint(flush=False):
                self.normalize_pos_order(type_facture=type_facture)
                self.env.flush_all()
        except Exception as exc:
            # Le savepoint a annule les ecritures partielles ; on repart d'un cache propre.
            self.env.invalidate_all()
            message = str(exc) or exc.__class__.__name__
            _logger.warning("Normalisation impossible pour l'ordre %s : %s", self.name, message)
            self.write({
                'normalization_status': 'to_normalize',
                'normalization_error': message,
            })
            if isinstance(exc, NormalizationUnavailable):
                # Panne d'infrastructure : alimente le disjoncteur.
                self.company_id.sudo()._register_normalization_failure(message)
            return False
        self.company_id.sudo()._register_normalization_success()
        return True

    def action_normalize_pos_order(self):
        """Bouton « Normaliser » : rattrapage manuel d'une vente non normalisée."""
        for order in self:
            if order.is_normalized:
                raise ValidationError(_("La commande %s est déjà normalisée.") % order.name)
            if order.state == 'invoiced':
                raise ValidationError(_("Les ordres facturés doivent être gérés via la facture (account.move)."))
            order.normalize_pos_order(type_facture=order._get_invoice_type())
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Succès'),
                'message': _("Vente normalisée avec succès."),
                'type': 'success',
                'sticky': False,
            }
        }

    def action_normalize_pending_orders(self):
        """Action de masse : renvoie à la DGI toutes les ventes en attente.

        A utiliser au retour du réseau. Les échecs n'interrompent pas le lot :
        chaque commande garde son motif d'échec pour un nouvel essai.
        """
        pending = self.filtered(lambda o: not o.is_normalized and o.state != 'invoiced' and o.name != '/')
        skipped = len(self) - len(pending)
        done, failed = 0, 0
        for order in pending:
            if order._try_normalize_pos_order(type_facture=order._get_invoice_type()):
                done += 1
            else:
                failed += 1
        message = _("%s vente(s) normalisée(s), %s en échec.") % (done, failed)
        if skipped:
            message += _(" %s commande(s) ignorée(s) (déjà normalisées ou facturées).") % skipped
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Normalisation par lot") if not failed else _("Normalisation partielle"),
                'message': message,
                'type': 'success' if not failed else 'warning',
                'sticky': True,
            }
        }

    @api.model
    def _cron_normalize_pending(self, limit=100):
        """Rattrapage automatique : reprend la normalisation dès le retour de la DGI.

        Pour chaque société, on ne fait qu'un seul appel de test. S'il échoue, on
        n'insiste pas : la suspension est maintenue jusqu'au prochain passage. S'il
        réussit, la suspension est levée et les ventes en attente partent une à une,
        avec un commit par vente — une facture acceptée par e-MECeF ne doit jamais
        être perdue par un rollback ultérieur.
        """
        companies = self.env['res.company'].sudo().search([
            ('company_token', '!=', False),
            ('pos_normalization_active', '=', True),
        ])
        for company in companies:
            orders = self.sudo().with_company(company).search([
                ('company_id', '=', company.id),
                ('is_normalized', '=', False),
                ('state', 'in', ['paid', 'done']),
                ('name', '!=', '/'),
            ], order='date_order asc', limit=limit)

            if not orders and not company.pos_normalization_auto_paused:
                continue

            if not company._ping_normalization_server():
                _logger.info("Rattrapage reporté pour %s : e-MECeF ne répond pas (%s vente(s) en attente).",
                             company.name, len(orders))
                continue

            company._register_normalization_success()
            self.env.cr.commit()

            if not orders:
                continue

            _logger.info("Rattrapage de %s vente(s) P.O.S pour %s.", len(orders), company.name)
            done = 0
            for order in orders:
                if order._try_normalize_pos_order(type_facture=order._get_invoice_type()):
                    done += 1
                self.env.cr.commit()
                if company.pos_normalization_auto_paused:
                    # La DGI est retombée en cours de lot : on s'arrête là.
                    _logger.warning("Rattrapage interrompu pour %s : e-MECeF de nouveau indisponible.",
                                    company.name)
                    break
            _logger.info("Rattrapage terminé pour %s : %s/%s vente(s) normalisée(s).",
                         company.name, done, len(orders))

    def refund(self):
        res = super(PosOrder, self).refund()
        for order in self:
            if order.refunded_order_id:
                order.write({'invoice_type': 'FA'})
        return res

    def action_normalize_refunded_order(self):
        for order in self:
            if not order.refunded_order_id:
                raise ValidationError(_("Cet ordre n'est pas un remboursement."))
            if order.state == 'invoiced':
                raise ValidationError(_("Les ordres facturés ne peuvent pas être normalisés manuellement."))
            order.normalize_pos_order(type_facture='FA', force=True)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Succès!'),
                'message': _("Commande de remboursement normalisée avec succès (type: FA)."),
                'type': 'success',
                'sticky': True,
            }
        }
    
    def action_renormalize_pos_order(self):
        for order in self:
            if order.state == 'invoiced':
                raise ValidationError(_("Les ordres facturés doivent être gérés via la facture (account.move)."))
            order.normalize_pos_order(force=True)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Succès!'),
                'message': _("Vente renormalisée avec succès."),
                'type': 'success',
                'sticky': False,
            }
        }

    def _norma_request(self, method, url, **kwargs):
        """Appel e-MECeF avec timeout, et erreur réseau traduite en message métier."""
        kwargs.setdefault('timeout', API_TIMEOUT)
        try:
            return requests.request(method, url, **kwargs)
        except requests.exceptions.RequestException as exc:
            _logger.warning("Appel e-MECeF échoué (%s %s) : %s", method, url, exc)
            raise NormalizationUnavailable(_("Serveur e-MECeF (DGI) injoignable : %s") % exc)

    def normalize_pos_order(self, type_facture='FV', force=False):
        self.ensure_one()

        if self.refunded_order_id or self.amount_total < 0:
            type_facture = 'FA'

        if self.is_normalized and not force:
            raise ValidationError(_("Cet ordre a déjà été normalisé (type: %s).") % self.invoice_type)

        if not self.company_id.company_token:
            raise ValidationError(_("Token entreprise manquant."))

        headers = {"Authorization": "Bearer " + self.company_id.company_token}
        status_url = DEMO_URL + "info/status" if self.company_id.company_mode == 'test' else PRODUCTION_URL + "info/status"
        status_response = self._norma_request('GET', status_url, headers=headers)

        # Token expire ou serveur en vrac : rien ne passera tant que ce n'est pas
        # regle, autant suspendre plutot que faire patienter chaque client.
        if status_response.status_code == 401:
            raise NormalizationUnavailable(_("Token e-MECeF incorrect ou expiré."))

        if not status_response.ok:
            raise NormalizationUnavailable(
                _("Serveur e-MECeF indisponible (code %s).") % status_response.status_code)

        try:
            status_data = status_response.json()
        except ValueError:
            raise NormalizationUnavailable(
                _("Réponse e-MECeF illisible : %s") % status_response.text[:200])

        self.company_id.write({'company_ifu': status_data.get('ifu')})

        if not self.company_id.company_regime:
            raise ValidationError(_("Régime fiscal non configuré."))

        # === RECHERCHE DES TAXES AIB PAR TAUX (FIABLE) ===
        aib1_tax = self.env['account.tax'].search([('amount', '=', 1.0), ('type_tax_use', '=', 'sale')], limit=1)
        aib3_tax = self.env['account.tax'].search([('amount', '=', 3.0), ('type_tax_use', '=', 'sale')], limit=1)
        aib5_tax = self.env['account.tax'].search([('amount', '=', 5.0), ('type_tax_use', '=', 'sale')], limit=1)
        tva_tax = self.env['account.tax'].search([('amount', '=', 18.0), ('type_tax_use', '=', 'sale')], limit=1)

        lines = self.lines
        if not lines:
            raise ValidationError(_("Aucune ligne de commande trouvée."))

        # === CALCUL FORCÉ DES TOTAUX À PARTIR DES LIGNES (NE PAS FAIRE CONFIANCE À self.amount_*) ===
        total_ht = sum(line.price_subtotal for line in lines)
        total_tax_from_lines = sum(line.price_subtotal_incl - line.price_subtotal for line in lines)
        total_ttc_from_lines = sum(line.price_subtotal_incl for line in lines)

        # Arrondi pour éviter les problèmes de flottants
        total_ht = round(total_ht)
        total_tax_from_lines = round(total_tax_from_lines)
        total_ttc_from_lines = round(total_ttc_from_lines)

        _logger.info("Totaux recalculés → HT: %s | Taxe (AIB): %s | TTC: %s (vs self.amount_total: %s)",
                     total_ht, total_tax_from_lines, total_ttc_from_lines, self.amount_total)

        # Détection présence AIB
        has_aib = False
        total_aib = 0
        for line in lines:
            if aib1_tax in line.tax_ids_after_fiscal_position:
                total_aib += round(line.price_subtotal * 0.01)
                has_aib = True
            elif aib3_tax in line.tax_ids_after_fiscal_position:
                total_aib += round(line.price_subtotal * 0.03)
                has_aib = True
            elif aib5_tax in line.tax_ids_after_fiscal_position:
                total_aib += round(line.price_subtotal * 0.05)
                has_aib = True

        total_aib = round(total_aib)

        # === ASSIGNATION TAXGROUP ===
        for line in lines:
            taxes = line.tax_ids_after_fiscal_position
            if self.company_id.company_regime == "reel":
                if tva_tax in taxes:
                    line.taxgroup = 'B'
                else:
                    line.taxgroup = 'A'
            else:  # TPS / Simplifié
                if any(t in taxes for t in [aib1_tax, aib3_tax, aib5_tax]):
                    line.taxgroup = 'B'
                else:
                    line.taxgroup = 'E'

        # === CODE AIB ===
        aib_code = ""
        move_taxes = [tax for line in lines for tax in line.tax_ids_after_fiscal_position]
        if aib1_tax and aib1_tax in move_taxes:
            aib_code = "A"
        elif aib5_tax and aib5_tax in move_taxes:
            aib_code = "B"
        elif aib3_tax and aib3_tax in move_taxes:
            aib_code = "C"
        # Fallback absolu : s'il y a de la taxe et régime simplifié → AIB 1%
        elif has_aib or (total_tax_from_lines > 0 and self.company_id.company_regime != "reel"):
            aib_code = "A"
            _logger.warning("Forçage AIB à 'A' car taxe détectée (%s) en régime simplifié", total_tax_from_lines)

        _logger.info("Code AIB final : %s | AIB calculé : %s", aib_code or "aucun", total_aib)

        # === ITEMS ===
        items = []
        for line in lines:
            tax_line = round(line.price_subtotal_incl - line.price_subtotal)
            item = {
                'name': line.product_id.name or "Article",
                'price': int(round(line.price_unit)),
                'quantity': float(line.qty),
                'taxGroup': line.taxgroup or "E",
                'taxAmount': int(tax_line),  # ← montant réel de l'AIB
            }
            if line.discount > 0:
                discounted = line.price_unit * (1 - line.discount / 100)
                item.update({
                    'price': int(round(discounted)),
                    'originalPrice': int(round(line.price_unit)),
                    'priceModification': f"Remise {line.discount}%"
                })
            items.append(item)

        # === CLIENT / PAIEMENT ===
        client = {
            'contact': self.partner_id.phone or "",
            'ifu': self.partner_id.vat or "",
            'name': self.partner_id.name or "Client divers",
            'address': self.partner_id.street or "",
        }
        operator = {'id': self.user_id.id, 'name': self.user_id.name or ""}
        payment = [{'name': 'ESPECES', 'amount': int(total_ttc_from_lines)}]  # ← vrai TTC

        reference = ""
        if type_facture == 'FA':
            origin = self.refunded_order_id
            if not origin or not origin.secu_codemecefdgi:
                raise ValidationError(_("Code MECeF manquant sur l'original."))
            reference = origin.secu_codemecefdgi.replace("-", "")

        data = {
            "ifu": self.company_id.company_ifu,
            "aib": aib_code,
            "type": type_facture,
            "items": items,
            "client": client,
            "operator": operator,
            "payment": payment,
            "reference": reference,
        }

        _logger.info("Payload final API :\n%s", json.dumps(data, indent=2, ensure_ascii=False))

        # === ENVOI ===
        invoice_url = DEMO_URL + "invoice" if self.company_id.company_mode == 'test' else PRODUCTION_URL + "invoice"
        invoice_response = self._norma_request('POST', invoice_url, json=data, headers=headers)
        _logger.info("Réponse API invoice : %s %s", invoice_response.status_code, invoice_response.text)

        try:
            response_data = invoice_response.json()
        except ValueError:
            response_data = {}

        if invoice_response.status_code != 200:
            msg = response_data.get('message') or invoice_response.text[:200] or 'Erreur inconnue'
            if invoice_response.status_code >= 500:
                # Panne serveur, pas un refus metier : le disjoncteur doit s'ouvrir.
                raise NormalizationUnavailable(_("Serveur e-MECeF en erreur (%s) : %s")
                                               % (invoice_response.status_code, msg))
            raise ValidationError(_("Échec normalisation : %s") % msg)

        # L'API DGI peut repondre 200 avec un corps d'erreur (sans uid).
        # On surface le message metier au lieu de planter sur un KeyError.
        uid = response_data.get('uid')
        if not uid:
            err = (response_data.get('errorDesc')
                   or response_data.get('message')
                   or response_data.get('errorCode')
                   or invoice_response.text)
            _logger.error("Normalisation refusee (pas d'uid). Reponse API : %s", response_data)
            raise ValidationError(_("Echec normalisation : %s") % err)

        # Confirmation
        confirm_url = (DEMO_URL if self.company_id.company_mode == 'test' else PRODUCTION_URL) + f"invoice/{uid}/confirm"
        confirm_response = self._norma_request('PUT', confirm_url, headers=headers)
        try:
            confirm_data = confirm_response.json() if confirm_response.ok else {}
        except ValueError:
            confirm_data = {}

        # QR Code
        qr_text = confirm_data.get('qrCode') or ''
        qr_image = False
        if qr_text:
            qr = qrcode.QRCode(version=1, box_size=10, border=4)
            qr.add_data(qr_text)
            qr.make(fit=True)
            img = qr.make_image(fill='black', back_color='white')
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            qr_image = b64encode(buf.getvalue()).decode()

        # Sauvegarde
        self.write({
            'is_normalized': True,
            'normalization_status': 'normalized',
            'normalization_error': False,
            'normalization_date': fields.Date.today(),
            'normalizer_id': self.env.user.id,
            'secu_datetime': confirm_data.get('dateTime', ''),
            'secu_qrcode': qr_text,
            'secu_codemecefdgi': confirm_data.get('codeMECeFDGI', response_data.get('codeMECeFDGI', '')),
            'secu_counters': confirm_data.get('counters', ''),
            'secu_nim': confirm_data.get('nim', ''),
            'qr_code_image': qr_image,
            'invoice_type': type_facture,
        })

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Succès'),
                'message': _("Facture normalisée avec succès !"),
                'type': 'success',
                'sticky': False,
            }
        }


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"
    taxgroup = fields.Selection([
        ('A', "A"), ('B', "B"), ('C', "C"),
        ('D', "D"), ('E', "E"), ('F', "F"),
    ], string="Groupe fiscal")

    translated_product_name = fields.Char(related='full_product_name', readonly=True)


class PosOrderResponseData(models.Model):
    _name = 'pos.order.response.data'
    _description = "Données réponse normalisation POS"

    order_id = fields.Many2one('pos.order', required=True)
    uid = fields.Char(required=True)
    total = fields.Integer(required=True)
    total_tva = fields.Integer(required=True)
    total_ht = fields.Integer(required=True)

    _sql_constraints = [('unique_order_id', 'UNIQUE(order_id)', 'Une seule réponse par commande')]