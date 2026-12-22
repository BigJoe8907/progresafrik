# -*- coding: utf-8 -*-
from odoo import api, fields, models

from . import moteur_ia


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    scan_ia_cle_api = fields.Char(
        string="Cle API Anthropic (scan des factures)",
        config_parameter='facture_scan_ia.cle_api',
        help="Laissee vide, la cle du module « Import de releves bancaires "
             "(IA) » est utilisee si elle existe.")
    scan_ia_modele = fields.Char(
        string="Modele IA (scan des factures)",
        config_parameter='facture_scan_ia.modele',
        default=moteur_ia.MODELE_DEFAUT)
    scan_ia_effort = fields.Selection(
        selection=[
            ('low', "Faible"),
            ('medium', "Moyen"),
            ('high', "Eleve"),
        ],
        string="Niveau d'effort (scan des factures)",
        config_parameter='facture_scan_ia.effort',
        default=moteur_ia.EFFORT_DEFAUT,
        help="« Moyen » suffit pour une facture lisible ; « Eleve » pour des "
             "photos difficiles, au prix d'un cout et d'un delai superieurs.")
    scan_ia_creer_fournisseur = fields.Boolean(
        string="Creer les fournisseurs inconnus",
        config_parameter='facture_scan_ia.creer_fournisseur')
    scan_ia_prefixes_comptes = fields.Char(
        string="Racines de comptes proposees",
        config_parameter='facture_scan_ia.prefixes_comptes',
        help="Racines separees par des virgules (ex. 2,60,61,62,63,64,65). "
             "Vide : tous les comptes de charge et d'immobilisation.")
    scan_ia_email_factures = fields.Boolean(
        related='company_id.scan_ia_email_factures', readonly=False)
    scan_ia_email_depenses = fields.Boolean(
        related='company_id.scan_ia_email_depenses', readonly=False)
    scan_ia_apprentissage = fields.Boolean(
        related='company_id.scan_ia_apprentissage', readonly=False)
    scan_ia_decouper_pdf = fields.Boolean(
        related='company_id.scan_ia_decouper_pdf', readonly=False)
    scan_ia_verification_dgi = fields.Boolean(
        related='company_id.scan_ia_verification_dgi', readonly=False)
    scan_ia_adresses_factures = fields.Char(
        string="Adresse des factures", compute='_compute_scan_ia_adresses')
    scan_ia_adresse_depenses = fields.Char(
        string="Adresse des notes de frais", compute='_compute_scan_ia_adresses')

    @api.depends('company_id')
    def _compute_scan_ia_adresses(self):
        alias_depenses = self.env.ref('hr_expense.mail_alias_expense', raise_if_not_found=False)
        adresse_depenses = False
        if alias_depenses and alias_depenses.sudo().alias_name and alias_depenses.sudo().alias_domain:
            adresse_depenses = alias_depenses.sudo().display_name
        for settings in self:
            journaux = self.env['account.journal'].sudo().search([
                ('type', '=', 'purchase'),
                ('company_id', '=', settings.company_id.id),
            ])
            settings.scan_ia_adresses_factures = ", ".join(
                journal.alias_email for journal in journaux if journal.alias_email) or False
            settings.scan_ia_adresse_depenses = adresse_depenses
