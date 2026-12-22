# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    reappro_source = fields.Selection(
        related='company_id.reappro_source', readonly=False)
    reappro_excluded_categ_ids = fields.Many2many(
        related='company_id.reappro_excluded_categ_ids', readonly=False)
    reappro_period_days = fields.Integer(
        related='company_id.reappro_period_days', readonly=False)
    reappro_lead_days = fields.Integer(
        related='company_id.reappro_lead_days', readonly=False)
    reappro_use_supplier_delay = fields.Boolean(
        related='company_id.reappro_use_supplier_delay', readonly=False)
    reappro_service_z = fields.Float(
        related='company_id.reappro_service_z', readonly=False)
    reappro_cover_days = fields.Integer(
        related='company_id.reappro_cover_days', readonly=False)
    reappro_recent_days = fields.Integer(
        related='company_id.reappro_recent_days', readonly=False)
    reappro_rupture_days = fields.Integer(
        related='company_id.reappro_rupture_days', readonly=False)
    reappro_presence_min = fields.Float(
        related='company_id.reappro_presence_min', readonly=False)
    reappro_dormant_days = fields.Integer(
        related='company_id.reappro_dormant_days', readonly=False)
    reappro_low_rotation_days = fields.Integer(
        related='company_id.reappro_low_rotation_days', readonly=False)
    reappro_trend_up = fields.Float(
        related='company_id.reappro_trend_up', readonly=False)
    reappro_trend_down = fields.Float(
        related='company_id.reappro_trend_down', readonly=False)
    reappro_adi_max = fields.Float(
        related='company_id.reappro_adi_max', readonly=False)
    reappro_cv2_max = fields.Float(
        related='company_id.reappro_cv2_max', readonly=False)
    reappro_purchased_only = fields.Boolean(
        related='company_id.reappro_purchased_only', readonly=False)
    reappro_deduct_incoming = fields.Boolean(
        related='company_id.reappro_deduct_incoming', readonly=False)
    reappro_ignore_stockout_days = fields.Boolean(
        related='company_id.reappro_ignore_stockout_days', readonly=False)
    reappro_use_dow_profile = fields.Boolean(
        related='company_id.reappro_use_dow_profile', readonly=False)
    reappro_dow_min_days = fields.Integer(
        related='company_id.reappro_dow_min_days', readonly=False)
    reappro_cap_cover_by_shelf_life = fields.Boolean(
        related='company_id.reappro_cap_cover_by_shelf_life', readonly=False)
    reappro_respect_supplier_moq = fields.Boolean(
        related='company_id.reappro_respect_supplier_moq', readonly=False)
    reappro_report_active = fields.Boolean(
        related='company_id.reappro_report_active', readonly=False)
    reappro_report_partner_ids = fields.Many2many(
        related='company_id.reappro_report_partner_ids', readonly=False)
    reappro_report_include_alerts = fields.Boolean(
        related='company_id.reappro_report_include_alerts', readonly=False)
    reappro_report_skip_if_empty = fields.Boolean(
        related='company_id.reappro_report_skip_if_empty', readonly=False)
    reappro_auto_orderpoint = fields.Boolean(
        related='company_id.reappro_auto_orderpoint', readonly=False)
    reappro_cron_active = fields.Boolean(
        related='company_id.reappro_cron_active', readonly=False)

    def action_reappro_download_report(self):
        """Telecharge le classeur sans envoyer de courriel : le moyen le plus
        direct de verifier le contenu avant de le diffuser."""
        self.ensure_one()
        attachment = self.env['reappro.analysis'].report_attachment(
            self.company_id)
        if not attachment:
            raise UserError(_(
                "Aucune analyse n'est disponible pour cette societe. "
                "Lancez d'abord le calcul depuis Inventaire > "
                "Reapprovisionnement pilote."))
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'self',
        }

    def action_reappro_send_report_now(self):
        """Envoi immediat, pour verifier le contenu et les destinataires sans
        attendre la prochaine echeance."""
        self.ensure_one()
        mail = self.env['reappro.analysis'].send_report(self.company_id)
        if not mail:
            message = _(
                "Rien n'a ete envoye : verifiez qu'il y a des destinataires "
                "avec une adresse courriel, et qu'au moins une reference est "
                "sous son point de commande.")
            kind = 'warning'
        elif mail.attachment_ids:
            message = _(
                "Rapport envoye a %(d)s, avec le classeur « %(f)s » en piece "
                "jointe.",
                d=", ".join(self.company_id.reappro_report_partner_ids
                            .filtered('email').mapped('email')),
                f=mail.attachment_ids[0].name)
            kind = 'success'
        else:
            # Sans classeur, le rapport perd l'essentiel de son contenu :
            # mieux vaut le dire tout de suite que laisser le directeur
            # recevoir un courriel ampute sans que personne ne le sache.
            message = _(
                "Rapport envoye a %(d)s, mais SANS le classeur : la "
                "bibliotheque xlsxwriter est absente du serveur, ou aucune "
                "analyse n'a encore ete calculee pour cette societe.",
                d=", ".join(self.company_id.reappro_report_partner_ids
                            .filtered('email').mapped('email')))
            kind = 'warning'
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Rapport de reapprovisionnement"),
                'message': message,
                'type': kind,
                'sticky': kind == 'warning',
            },
        }
