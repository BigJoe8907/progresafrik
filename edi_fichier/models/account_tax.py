# -*- coding: utf-8 -*-
from odoo import api, fields, models

from .edi_constants import ALL_NATURES


class AccountTax(models.Model):
    _inherit = 'account.tax'

    edi_tax_category = fields.Selection(
        selection=[
            ('none', "Aucune (hors annexe EDI)"),
            ('tva', "TVA"),
            ('aib', "AIB (taxé sur la facture)"),
            ('aib_payment', "AIB retenu au paiement"),
            ('tvate', "TVATE - Retenue TVA des tiers étrangers"),
            ('prnr', "PRNR - Retenue sur prestations de non-résidents"),
            ('rirf', "RIRF - Retenue sur revenus fonciers (loyers)"),
        ],
        string="Catégorie EDI",
        default='none',
        help="Détermine dans quelle annexe EDI cette taxe est prise en compte.\n"
             "- TVA : alimente l'annexe TVA (TVA déductible sur achats).\n"
             "- AIB : alimente l'annexe AIB, taxe portée directement sur "
             "les lignes de facture.\n"
             "- AIB retenu au paiement : pour l'AIB 3 % sur prestations de "
             "service. La taxe n'apparaît pas sur la facture du "
             "prestataire ; elle est constatée au moment du paiement via "
             "le bouton « Comptabiliser la retenue AIB » de la facture.\n"
             "- TVATE : TVA retenue à la source sur les factures de "
             "fournisseurs étrangers (annexe TVATE).\n"
             "- PRNR : retenue sur les prestations rendues par des "
             "non-résidents (annexe PRNR) ; le taux de la taxe donne le "
             "taux de retenue.\n"
             "- RIRF : retenue sur les loyers versés (annexe RIRF) ; le "
             "taux de la taxe doit être 10 % ou 12 %.\n"
             "- Aucune : ignorée par le module EDI.")

    aib_payable_account_id = fields.Many2one(
        'account.account',
        string="Compte de retenue à reverser",
        help="Compte de passif sur lequel sera crédité le montant retenu "
             "au paiement (ex. « AIB à reverser à la DGI », « TVA retenue "
             "à reverser »). Requis pour les taxes prélevées au paiement : "
             "AIB retenu au paiement, TVATE, PRNR, RIRF.")

    aib_receivable_account_id = fields.Many2one(
        'account.account',
        string="Compte de retenue subie (ventes)",
        help="Compte d'actif sur lequel est débitée la retenue opérée par "
             "un CLIENT sur le règlement d'une facture de vente (crédit "
             "d'impôt à faire valoir : ex. « État, AIB retenu à la "
             "source »). Requis pour utiliser cette taxe comme « Taxe "
             "retenue » sur une facture client.")

    aib_payment_journal_id = fields.Many2one(
        'account.journal',
        string="Journal pour la retenue (OD)",
        domain="[('type', '=', 'general')]",
        help="Journal d'opérations diverses utilisé pour comptabiliser "
             "manuellement la retenue à la source depuis la facture, lorsque le "
             "paiement a été enregistré séparément (rapprochement "
             "bancaire ou paiement saisi à part). À renseigner pour "
             "activer le bouton « Comptabiliser la retenue » sur la "
             "facture. Sans incidence sur le flux automatique (write-off "
             "intégré au paiement via le wizard « Enregistrer un "
             "paiement »).")

    edi_nature = fields.Selection(
        selection=ALL_NATURES,
        string="Nature EDI",
        help="Nature de la déduction (TVA) ou de la retenue (AIB) "
             "telle qu'elle apparaîtra dans la feuille SAISIE de "
             "l'annexe. En la définissant ici, vous n'aurez plus à la "
             "choisir au moment de la génération du fichier.")

    edi_prorata = fields.Float(
        string="Prorata EDI",
        digits=(3, 2),
        compute='_compute_edi_prorata',
        store=True,
        help="Prorata de déduction utilisé dans la colonne « Prorata » "
             "de l'annexe TVA. Calculé automatiquement à partir de la "
             "répartition de la taxe pour les factures : on prend le "
             "pourcentage (« factor_percent ») de la première ligne de "
             "type « Taxe » et on le divise par 100.\n"
             "Exemples : 100 % → 1,00 ; 59 % → 0,59.")

    @api.depends(
        'repartition_line_ids',
        'repartition_line_ids.factor_percent',
        'repartition_line_ids.repartition_type',
        'repartition_line_ids.document_type',
    )
    def _compute_edi_prorata(self):
        for tax in self:
            lines = tax.repartition_line_ids.filtered(
                lambda l: l.repartition_type == 'tax'
                          and l.document_type == 'invoice')
            if lines:
                tax.edi_prorata = lines[0].factor_percent / 100.0
            else:
                tax.edi_prorata = 1.0
