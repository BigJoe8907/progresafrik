# -*- coding: utf-8 -*-
from odoo import fields, models

from .marge_analysis import SALES_SOURCES


class ResCompany(models.Model):
    _inherit = 'res.company'

    marge_target_rate = fields.Float(
        string="Taux de marque minimal (%)", default=25.0,
        help="Seuil en dessous duquel un article est signale en rouge. "
             "Le taux de marque rapporte la marge au prix de vente hors taxes.")
    marge_vigilance_rate = fields.Float(
        string="Haut de la zone de vigilance (%)", default=27.0,
        help="Entre le seuil minimal et cette valeur, l'article est signale en "
             "orange : la marge est atteinte mais sans reserve.")
    marge_source = fields.Selection(
        [('auto', "Automatique")] + SALES_SOURCES,
        string="Source des ventes", default='auto', required=True,
        help="Automatique : les tickets de caisse s'il y en a sur la periode, "
             "sinon les commandes de vente confirmees. Point de vente et "
             "commandes de vente : les deux sont additionnees, sans compter "
             "deux fois une commande reglee en caisse.")
    marge_basis = fields.Selection([
        ('real', "Prix reellement pratique"),
        ('catalog', "Prix catalogue"),
    ], string="Base du taux de marque", default='real',
        help="Prix reellement pratique : moyenne issue des ventes de la periode, "
             "remises comprises. C'est la marge effectivement realisee. "
             "Prix catalogue : prix de la fiche produit, hors taxes.")
    marge_period_days = fields.Integer(
        string="Periode analysee (jours)", default=90,
        help="Profondeur d'historique retenue pour les volumes, le prix reellement "
             "pratique et la couverture de stock.")
    marge_dormant_days = fields.Integer(
        string="Seuil de stock dormant (jours)", default=90,
        help="Un article en stock qui n'a rien vendu sur cette duree immobilise de "
             "la tresorerie sans contrepartie.")
    marge_coverage_alert_days = fields.Integer(
        string="Couverture excessive (jours)", default=60,
        help="Au-dela de cette couverture, le stock est juge disproportionne au "
             "regard des ventes reelles.")
    marge_cron_active = fields.Boolean(
        string="Recalcul automatique hebdomadaire", default=False,
        help="Active la tache planifiee de recalcul de l'analyse des marges.")
