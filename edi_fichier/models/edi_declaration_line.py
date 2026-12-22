# -*- coding: utf-8 -*-
from odoo import api, fields, models

from .edi_constants import ALL_NATURES, AIB_TAUX, CNSS_CONTRACT_NATURES


class EdiDeclarationLine(models.Model):
    _name = 'edi.declaration.line'
    _description = "Ligne de déclaration EDI"
    _order = 'declaration_id, sequence, id'

    declaration_id = fields.Many2one(
        'edi.declaration', string="Déclaration",
        required=True, ondelete='cascade', index=True)
    declaration_type = fields.Selection(
        related='declaration_id.declaration_type', store=True)
    company_id = fields.Many2one(
        related='declaration_id.company_id', store=True)
    currency_id = fields.Many2one(related='declaration_id.currency_id')

    sequence = fields.Integer(string="N° d'ordre", default=0)
    move_id = fields.Many2one(
        'account.move', string="Pièce comptable", ondelete='set null')
    partner_id = fields.Many2one('res.partner', string="Tiers")
    ifu = fields.Char(
        string="IFU",
        help="IFU du fournisseur (AIB / TVA), du propriétaire (RIRF) "
             "ou du salarié (DGI-CNSS). 13 chiffres.")
    partner_name = fields.Char(
        string="Nom / Raison sociale",
        help="Raison sociale du tiers, ou NOM du salarié (DGI-CNSS).")
    invoice_number = fields.Char(
        string="Référence facture / contrat",
        help="Référence de la facture (ou du contrat de bail pour "
             "l'annexe RIRF).")
    invoice_date = fields.Date(string="Date facture")

    base_amount = fields.Monetary(
        string="Base / Prix HT", currency_field='currency_id',
        help="Montant HT, base d'imposition, loyers versés ou "
             "rémunération brute (DGI-CNSS).")
    edi_nature = fields.Selection(
        selection=ALL_NATURES, string="Nature")

    # --- Spécifique AIB -------------------------------------------------
    taux_aib = fields.Selection(
        selection=AIB_TAUX, string="Taux AIB")

    # --- Spécifique TVA -------------------------------------------------
    nature_bien = fields.Char(
        string="Nature du bien/service",
        help="Colonne facultative « Nature du bien, service ou "
             "immobilisation » de l'annexe TVA.")
    prorata = fields.Float(
        string="Prorata", default=1.0, digits=(3, 2),
        help="Prorata de déduction (0 à 1).")

    # --- Retenues à la source : TVATE / PRNR / RIRF -----------------------
    taux_retenue = fields.Float(
        string="Taux de retenue", digits=(6, 4),
        help="TVATE : part de la TVA retenue (1 = totalité).\n"
             "PRNR : taux appliqué au montant des prestations.\n"
             "RIRF : 0,10 ou 0,12 (valeurs admises par la DGI).")
    country_name = fields.Char(
        string="Pays", help="Pays du prestataire non-résident (PRNR).")
    address = fields.Char(
        string="Adresse",
        help="PRNR : adresse du prestataire. RIRF : adresse / QIP / ZIP "
             "/ REP de l'immeuble loué.")
    period_start = fields.Date(
        string="Période du",
        help="RIRF : début de la période couverte par les loyers versés.")
    period_end = fields.Date(
        string="Période au",
        help="RIRF : fin de la période couverte par les loyers versés.")

    # --- Déclaration commune DGI-CNSS -----------------------------------
    employer_number = fields.Char(string="N° employeur CNSS")
    ssn = fields.Char(string="N° sécurité sociale")
    first_name = fields.Char(string="Prénoms")
    contract_nature = fields.Selection(
        selection=CNSS_CONTRACT_NATURES, string="Nature du contrat")
    risk_rate = fields.Float(
        string="Taux de risque prof.", digits=(5, 4),
        help="Taux de risques professionnels affilié au n° employeur "
             "(0 ; 0,01 ; 0,02 ; 0,03 ; 0,04).")
    hire_date = fields.Date(string="Date d'embauche")
    leave_date = fields.Date(string="Date de débauchage")
    days_assimilated = fields.Integer(string="Jours assimilés")
    salary_recall = fields.Monetary(
        string="Rappels de salaires", currency_field='currency_id')
    recall_period = fields.Char(string="Période des rappels")
    retirement_indemnity = fields.Monetary(
        string="Indemnité de départ à la retraite",
        currency_field='currency_id')
    dismissal_indemnity = fields.Monetary(
        string="Indemnité de licenciement", currency_field='currency_id')
    other_bonuses = fields.Monetary(
        string="Autres primes et indemnités", currency_field='currency_id')
    benefits_in_kind = fields.Monetary(
        string="Avantages en nature", currency_field='currency_id')
    health_insurance = fields.Monetary(
        string="Cotisation assurance maladie", currency_field='currency_id')

    # Colonnes qui composent, avec la rémunération (M), le « total des
    # rémunérations par salarié » de l'annexe DGI-CNSS. Le classeur en fait
    # lui-même la somme : T = M+N+P+Q+R+S.
    _DGICNSS_REMUNERATION_FIELDS = (
        'salary_recall', 'retirement_indemnity', 'dismissal_indemnity',
        'other_bonuses', 'benefits_in_kind',
    )

    def _edi_declared_base(self):
        """Rémunération que l'annexe déclare pour cette ligne.

        La déclaration commune répartit la rémunération sur six colonnes,
        et le classeur les additionne. Ne totaliser que la colonne M
        sous-estimait le total à l'écran alors que le fichier, lui, était
        juste — un bulletin de 804 906 F s'affichait « 350 000 ». C'est
        l'écran que l'on regarde avant d'envoyer.

        Les autres annexes n'ont qu'une base : rien ne change pour elles.
        """
        self.ensure_one()
        base = self.base_amount or 0.0
        if self.declaration_type != 'dgicnss':
            return base
        return base + sum(
            self[champ] or 0.0
            for champ in self._DGICNSS_REMUNERATION_FIELDS)

    tax_amount = fields.Monetary(
        string="Montant taxe / retenue", compute='_compute_tax_amount',
        store=True, readonly=False, currency_field='currency_id',
        help="AIB = base × taux ; TVA = base × 18 % (indicatif) ; "
             "TVATE = base × 18 % × taux ; PRNR / RIRF = base × taux ; "
             "DGI-CNSS = montant de l'ITS (saisi ou issu de la paie).")

    @api.depends('base_amount', 'taux_aib', 'taux_retenue',
                 'declaration_type')
    def _compute_tax_amount(self):
        for line in self:
            dtype = line.declaration_type
            if dtype == 'aib':
                line.tax_amount = line.base_amount * float(line.taux_aib or '0')
            elif dtype == 'tva':
                line.tax_amount = line.base_amount * 0.18
            elif dtype == 'tvate':
                line.tax_amount = (line.base_amount * 0.18
                                   * (line.taux_retenue or 0.0))
            elif dtype in ('prnr', 'rirf'):
                line.tax_amount = line.base_amount * (line.taux_retenue or 0.0)
            else:
                # DGI-CNSS : l'ITS vient de la paie ou de la saisie
                # manuelle, on conserve la valeur en place.
                line.tax_amount = line.tax_amount

    def _edi_values(self):
        """Valeurs « plates » de la ligne pour le moteur de disposition
        (``edi_layouts.build_row``)."""
        self.ensure_one()
        keys = (
            'ifu', 'partner_name', 'invoice_number', 'invoice_date',
            'edi_nature', 'base_amount', 'taux_aib', 'nature_bien',
            'prorata', 'taux_retenue', 'tax_amount', 'country_name',
            'address', 'period_start', 'period_end', 'employer_number',
            'ssn', 'first_name', 'contract_nature', 'risk_rate',
            'hire_date', 'leave_date', 'days_assimilated', 'salary_recall',
            'recall_period', 'retirement_indemnity', 'dismissal_indemnity',
            'other_bonuses', 'benefits_in_kind', 'health_insurance',
        )
        return {k: self[k] for k in keys}
