# -*- coding: utf-8 -*-
import base64
import os
from datetime import date
from calendar import monthrange

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .edi_constants import (
    MONTHS, MONTHS_SAISIE, DECLARATION_TYPES, INVOICE_BASED_TYPES,
    FILE_CODES, IFU_REQUIRED_TYPES, RIRF_TAUX, CNSS_RISK_RATES,
    WITHHOLDING_CATEGORY_BY_TYPE, TYPE_TAX_CATEGORIES,
)
from .edi_layouts import build_row, REQUIRED_FIELDS
from .edi_xlsm_filler import fill_template, MAX_DATA_ROWS

# Nom de la feuille de saisie dans les classeurs DGI.
SHEET_SAISIE = 'SAISIE'

# Répertoire racine du module (pour accéder aux modèles embarqués).
_MODULE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Noms des classeurs modèles embarqués dans le dossier templates/.
BUNDLED_TEMPLATES = {
    dtype: 'edi-annexe-%s.xlsm' % code for dtype, code in FILE_CODES.items()
}


class EdiDeclaration(models.Model):
    _name = 'edi.declaration'
    _description = "Déclaration / Fichier EDI (annexe DGI Bénin)"
    _order = 'period_year desc, id desc'
    _rec_name = 'name'

    name = fields.Char(
        string="Référence", required=True, copy=False, readonly=True,
        default=lambda self: _('Nouveau'))
    declaration_type = fields.Selection(
        selection=DECLARATION_TYPES,
        string="Type d'annexe", required=True, default='tva')
    period_month = fields.Selection(
        selection=MONTHS, string="Mois", required=True,
        default=lambda self: str(fields.Date.context_today(self).month))
    period_year = fields.Integer(
        string="Année", required=True,
        default=lambda self: fields.Date.context_today(self).year)
    date_from = fields.Date(
        string="Du", compute='_compute_period_dates', store=True)
    date_to = fields.Date(
        string="Au", compute='_compute_period_dates', store=True)
    company_id = fields.Many2one(
        'res.company', string="Société", required=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(
        related='company_id.currency_id', string="Devise")
    company_ifu = fields.Char(
        related='company_id.vat', string="IFU déclarant")

    state = fields.Selection(
        selection=[
            ('draft', "Brouillon"),
            ('collected', "Lignes collectées"),
            ('generated', "Fichier généré"),
        ],
        string="État", default='draft', required=True, copy=False)

    line_ids = fields.One2many(
        'edi.declaration.line', 'declaration_id', string="Lignes", copy=False)
    line_count = fields.Integer(
        string="Nombre de lignes", compute='_compute_totals')
    total_base = fields.Monetary(
        string="Total base / HT", compute='_compute_totals',
        currency_field='currency_id')
    total_tax = fields.Monetary(
        string="Total taxe / retenue", compute='_compute_totals',
        currency_field='currency_id')

    template_id = fields.Many2one(
        'edi.template', string="Modèle EDI",
        help="Classeur modèle utilisé. Laissez vide pour utiliser "
             "automatiquement le modèle actif du type choisi.")
    file_data = fields.Binary(string="Fichier EDI", copy=False, readonly=True)
    file_name = fields.Char(string="Nom du fichier", copy=False, readonly=True)
    generation_date = fields.Datetime(
        string="Date de génération", copy=False, readonly=True)
    generated_by = fields.Many2one(
        'res.users', string="Généré par", copy=False, readonly=True)

    # ------------------------------------------------------------------
    # Champs calculés
    # ------------------------------------------------------------------
    @api.depends('period_month', 'period_year')
    def _compute_period_dates(self):
        for rec in self:
            if rec.period_month and rec.period_year:
                month = int(rec.period_month)
                last_day = monthrange(rec.period_year, month)[1]
                rec.date_from = date(rec.period_year, month, 1)
                rec.date_to = date(rec.period_year, month, last_day)
            else:
                rec.date_from = rec.date_to = False

    @api.depends('line_ids', 'line_ids.base_amount', 'line_ids.tax_amount')
    def _compute_totals(self):
        for rec in self:
            rec.line_count = len(rec.line_ids)
            rec.total_base = sum(
                ligne._edi_declared_base() for ligne in rec.line_ids)
            rec.total_tax = sum(rec.line_ids.mapped('tax_amount'))

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('Nouveau')) == _('Nouveau'):
                seq = self.env['ir.sequence'].next_by_code('edi.declaration')
                vals['name'] = seq or _('Nouveau')
        return super().create(vals_list)

    # ------------------------------------------------------------------
    # Annexes disponibles (pilotées par le paramétrage des taxes)
    # ------------------------------------------------------------------
    @api.model
    def _available_declaration_types(self, company=None):
        """Types d'annexe proposés à la génération pour une société.

        Une annexe alimentée par les factures est disponible dès qu'au
        moins une taxe active de la société porte une de ses catégories
        EDI (voir ``TYPE_TAX_CATEGORIES``). La déclaration DGI-CNSS est
        disponible si le module pont paie (edi_fichier_hr_payroll) est
        installé. Si rien n'est encore paramétré, toutes les annexes
        sont proposées pour ne pas bloquer l'utilisateur."""
        company = company or self.env.company
        Tax = self.env['account.tax'].sudo()
        available = []
        for key, label in DECLARATION_TYPES:
            if key == 'dgicnss':
                ok = bool(self.env['ir.module.module'].sudo().search_count([
                    ('name', '=', 'edi_fichier_hr_payroll'),
                    ('state', '=', 'installed'),
                ]))
            else:
                ok = bool(Tax.search_count([
                    ('company_id', '=', company.id),
                    ('edi_tax_category', 'in', TYPE_TAX_CATEGORIES[key]),
                ]))
            if ok:
                available.append((key, label))
        return available or list(DECLARATION_TYPES)

    # ------------------------------------------------------------------
    # Collecte des lignes depuis les factures
    # ------------------------------------------------------------------
    def _type_label(self):
        return dict(self._fields['declaration_type'].selection)[
            self.declaration_type]

    def _category(self):
        """Catégorie EDI des taxes à rechercher sur les factures. Pour
        les annexes alimentées par les factures, elle est identique au
        type d'annexe (voir account.tax.edi_tax_category)."""
        return self.declaration_type

    def _get_target_move_types(self):
        """Types de pièces analysés selon le type d'annexe.

        - AIB : à la fois les ventes (clients à qui on a facturé l'AIB,
                = AIB collecté) ET les achats (fournisseurs qui nous ont
                facturé l'AIB, = AIB acquitté).
        - TVA, TVATE, PRNR, RIRF : uniquement factures et avoirs
                fournisseurs (déductions et retenues à la source ne
                concernent que les achats).
        """
        if self.declaration_type == 'aib':
            return ['out_invoice', 'out_refund', 'in_invoice', 'in_refund']
        return ['in_invoice', 'in_refund']

    @api.model
    def _compute_move_amounts(self, move, category):
        """Retourne (base_ht, montant_taxe, taux, taxe_appariée) pour une
        pièce et une catégorie de taxe EDI ('tva', 'aib', 'tvate',
        'prnr', 'rirf').

        Si AUCUNE taxe portant la catégorie EDI demandée n'est trouvée
        sur la pièce, on retourne des montants nuls. La pièce sera alors
        ignorée par la collecte : seules les factures sur lesquelles
        une taxe de la catégorie est effectivement appliquée apparaîtront
        dans la déclaration.

        La « taxe appariée » est la première taxe rencontrée portant la
        catégorie demandée : c'est elle qui fournit la nature EDI, le
        prorata (TVA) ou le taux de retenue à reporter sur la ligne."""
        base = tax = rate = 0.0
        matched = self.env['account.tax']
        for line in move.line_ids:
            if line.tax_line_id and line.tax_line_id.edi_tax_category == category:
                tax += abs(line.balance)
        for line in move.invoice_line_ids:
            if line.display_type in ('line_section', 'line_note'):
                continue
            matching = line.tax_ids.filtered(
                lambda t: t.edi_tax_category == category)
            if matching:
                base += abs(line.balance)
                if not matched:
                    matched = matching[0]
                    rate = abs(matched.amount)
        return base, tax, rate, matched

    @api.model
    def _rate_to_taux(self, rate):
        """Associe un taux de taxe Odoo à une valeur AIB autorisée."""
        mapping = {
            1.0: '0.01', 3.0: '0.03', 5.0: '0.05',
            0.01: '0.01', 0.03: '0.03', 0.05: '0.05',
        }
        return mapping.get(round(rate, 4))

    @api.model
    def _rate_to_fraction(self, rate):
        """Convertit un taux Odoo (12 ou 0,12) en fraction (0,12)."""
        rate = abs(rate or 0.0)
        return round(rate / 100.0, 4) if rate > 1.0 else round(rate, 4)

    @api.model
    def _partner_address(self, partner):
        """Adresse sur une ligne (rue, ville, pays) d'un tiers."""
        parts = [partner.street, partner.street2, partner.zip,
                 partner.city, partner.state_id.name,
                 partner.country_id.name]
        return ' '.join(p.strip() for p in parts if p and p.strip())

    def _collect_aib_extra_lines(self, current_seq):
        """Hook destiné aux modules d'extension qui veulent ajouter des
        lignes AIB additionnelles (par exemple à partir de notes de
        frais).

        Renvoie une liste de dicts de valeurs prêts pour la création
        d'une ``edi.declaration.line``. Le caller assignera
        ``sequence`` et ``declaration_id`` ; tous les autres champs
        métier doivent être fournis (``move_id``, ``partner_id``,
        ``ifu``, ``partner_name``, ``invoice_number``, ``invoice_date``,
        ``base_amount``, ``edi_nature``, ``taux_aib``...).

        Implémentation par défaut : aucune ligne additionnelle.
        """
        self.ensure_one()
        return []

    def _collect_dgicnss_lines(self):
        """Hook : lignes de la déclaration commune DGI-CNSS (une par
        salarié) pour la période.

        Le module de base ne connaît pas la paie ; l'implémentation est
        fournie par le module pont ``edi_fichier_hr_payroll`` (fiches de
        paie validées de la période). Sans ce module, les lignes se
        saisissent manuellement (bouton « Saisie manuelle »).

        Renvoie une liste de dicts de valeurs ``edi.declaration.line``
        (sans ``sequence`` ni ``declaration_id``).
        """
        self.ensure_one()
        return []

    def _line_vals_from_move(self, move, base, tax_amount, rate, matched_tax,
                             seq, category):
        """Construit le dict de valeurs pour une ligne de déclaration EDI
        à partir d'une pièce comptable et de ses montants déjà calculés."""
        sign = -1 if move.move_type in ('in_refund', 'out_refund') else 1
        partner = move.partner_id
        # Référence : achat = move.ref (saisie par le fournisseur),
        # vente = move.name (notre propre numéro de facture).
        if move.move_type in ('in_invoice', 'in_refund'):
            invoice_number = move.ref or ''
        else:
            invoice_number = move.name or ''
        vals = {
            'declaration_id': self.id,
            'sequence': seq,
            'move_id': move.id,
            'partner_id': partner.id,
            'ifu': partner.vat or '',
            'partner_name': partner.display_name,
            'invoice_number': invoice_number,
            'invoice_date': move.invoice_date,
            'base_amount': base * sign,
        }
        if category == 'aib':
            vals['edi_nature'] = matched_tax.edi_nature if matched_tax else False
            vals['taux_aib'] = self._rate_to_taux(rate)
        elif category == 'tva':
            vals['edi_nature'] = matched_tax.edi_nature if matched_tax else False
            vals['prorata'] = matched_tax.edi_prorata if matched_tax else 1.0
        elif category == 'tvate':
            # Taux de prélèvement = part de la TVA (18 %) retenue :
            # taxe à 18 % -> 1 (totalité), taxe à 9 % -> 0,5.
            vals['taux_retenue'] = round(abs(rate) / 18.0, 4) if rate else 1.0
        elif category == 'prnr':
            vals.update({
                'taux_retenue': self._rate_to_fraction(rate),
                'country_name': partner.country_id.name or '',
                'address': self._partner_address(partner),
            })
        elif category == 'rirf':
            vals.update({
                'taux_retenue': self._rate_to_fraction(rate),
                'address': self._partner_address(partner),
                'period_start': self.date_from,
                'period_end': self.date_to,
            })
        return vals

    def _collect_invoice_lines(self):
        """Lignes issues des factures de la période pour les annexes
        alimentées par les taxes (AIB, TVA, TVATE, PRNR, RIRF)."""
        self.ensure_one()
        category = self._category()
        line_vals = []
        seq = 0

        # Chemin 1 : factures de la période avec une taxe de la catégorie
        # demandée appliquée directement sur les lignes (TVA, AIB
        # classique 1 % / 5 %, retenues TVATE / PRNR / RIRF).
        moves = self.env['account.move'].search([
            ('company_id', '=', self.company_id.id),
            ('state', '=', 'posted'),
            ('move_type', 'in', self._get_target_move_types()),
            ('invoice_date', '>=', self.date_from),
            ('invoice_date', '<=', self.date_to),
        ], order='invoice_date, name')
        seen_moves = set()
        for move in moves:
            base, tax_amount, rate, matched_tax = self._compute_move_amounts(
                move, category)
            if not base and not tax_amount:
                continue
            seq += 1
            line_vals.append(self._line_vals_from_move(
                move, base, tax_amount, rate, matched_tax, seq, category))
            seen_moves.add(move.id)

        # Chemin 2 (AIB, TVATE, PRNR, RIRF) : retenues à la source
        # effectivement prélevées au paiement DANS la période (une
        # ligne par paiement ou OD, au prorata du montant réglé). La
        # période s'évalue sur la date de la retenue, pas sur
        # invoice_date. La catégorie de la taxe retenue détermine
        # l'annexe.
        tax_category = WITHHOLDING_CATEGORY_BY_TYPE.get(category)
        if tax_category:
            # Seules les retenues que NOUS opérons (achats) sont
            # déclarées dans nos annexes ; les retenues subies de la part
            # des clients (ventes) sont un crédit d'impôt, justifié par
            # les attestations des clients, hors de ces annexes.
            withholdings = self.env['edi.aib.withholding'].search([
                ('company_id', '=', self.company_id.id),
                ('move_id.state', '=', 'posted'),
                ('move_id.move_type', 'in', ('in_invoice', 'in_refund')),
                ('tax_id.edi_tax_category', '=', tax_category),
                ('date', '>=', self.date_from),
                ('date', '<=', self.date_to),
            ], order='date, id')
            for withholding in withholdings:
                move = withholding.move_id
                if move.id in seen_moves:
                    # Déjà collectée via une taxe AIB sur les lignes.
                    continue
                tax = withholding.tax_id or move.aib_payment_tax_id
                if not tax:
                    continue
                base = withholding.base_amount
                tax_amount = withholding.amount
                rate = abs(tax.amount)
                if not base and not tax_amount:
                    continue
                seq += 1
                vals = self._line_vals_from_move(
                    move, base, tax_amount, rate, tax, seq, category)
                vals['invoice_date'] = move.invoice_date
                line_vals.append(vals)

        # Chemin 3 : hook pour les sources additionnelles (notes de
        # frais, etc.) — utilisé par les modules d'extension qui
        # ajoutent leurs propres lignes (par exemple
        # edi_fichier_hr_expense pour les retenues AIB sur dépenses
        # remboursées dans la période).
        if category == 'aib':
            extra = self._collect_aib_extra_lines(seq)
            for vals in extra:
                seq += 1
                vals['sequence'] = seq
                vals['declaration_id'] = self.id
                line_vals.append(vals)
        return line_vals

    def _no_lines_error(self):
        """Message d'erreur quand la collecte ne trouve rien."""
        if self.declaration_type == 'dgicnss':
            return _(
                "Aucune fiche de paie validée n'a été trouvée pour %s/%s.\n\n"
                "Vérifiez que :\n"
                "- le module « Fichier EDI - Paie (DGI-CNSS) » "
                "(edi_fichier_hr_payroll) est installé ;\n"
                "- des fiches de paie sont validées sur la période.\n\n"
                "Vous pouvez aussi utiliser « Saisie manuelle » pour "
                "renseigner les salariés vous-même."
            ) % (self.period_month, self.period_year)
        scope = (_("ventes et achats") if self.declaration_type == 'aib'
                 else _("achats"))
        return _(
            "Aucune facture correspondante n'a été trouvée pour %s/%s "
            "(périmètre : %s).\n\nVérifiez que :\n"
            "- des factures sont comptabilisées sur la période ;\n"
            "- les taxes concernées portent bien la catégorie EDI "
            "« %s » (menu Configuration ▸ Taxes ▸ onglet Fichier EDI).\n\n"
            "Vous pouvez aussi utiliser « Saisie manuelle »."
        ) % (self.period_month, self.period_year, scope,
             self._category().upper())

    def action_collect_lines(self):
        """Analyse les données de la période et (re)génère les lignes
        de la déclaration.

        - TVA / TVATE / PRNR / RIRF : factures fournisseurs portant une
          taxe de la catégorie EDI correspondante.
        - AIB : factures clients/fournisseurs avec taxe AIB appliquée
          sur les lignes, ET factures fournisseurs avec retenue AIB
          comptabilisée au paiement (catégorie « AIB retenu au
          paiement »).
        - DGI-CNSS : fiches de paie validées de la période (module
          edi_fichier_hr_payroll).
        """
        self.ensure_one()
        if not self.date_from or not self.date_to:
            raise UserError(_("Veuillez renseigner le mois et l'année."))

        self.line_ids.unlink()

        if self.declaration_type in INVOICE_BASED_TYPES:
            line_vals = self._collect_invoice_lines()
        else:
            line_vals = []
            for seq, vals in enumerate(self._collect_dgicnss_lines(), 1):
                vals['sequence'] = seq
                vals['declaration_id'] = self.id
                line_vals.append(vals)

        if not line_vals:
            raise UserError(self._no_lines_error())

        if len(line_vals) > MAX_DATA_ROWS:
            raise UserError(_(
                "La déclaration comporte %s lignes ; le modèle Excel en "
                "accepte %s au maximum. Scindez la déclaration en plusieurs "
                "périodes ou fichiers."
            ) % (len(line_vals), MAX_DATA_ROWS))

        self.env['edi.declaration.line'].create(line_vals)
        self.state = 'collected'
        return True

    def action_manual_entry(self):
        """Passe en saisie manuelle : les lignes sont renseignées à la
        main (ou complétées) avant génération du fichier."""
        for rec in self:
            if rec.state == 'draft':
                rec.state = 'collected'
        return True

    # ------------------------------------------------------------------
    # Génération du fichier EDI à partir du modèle
    # ------------------------------------------------------------------
    def _get_template_data(self):
        """Renvoie (octets_du_modèle, nom_de_fichier).

        Priorité : 1) modèle explicitement choisi sur la déclaration ;
        2) modèle actif enregistré dans Odoo ; 3) modèle embarqué dans
        le module (dossier templates/)."""
        self.ensure_one()
        template = self.template_id or self.env['edi.template'].get_template_for(
            self.declaration_type, self.company_id)
        if template:
            return (base64.b64decode(template.template_file),
                    template.template_filename or 'edi-annexe.xlsm')

        # Modèle embarqué dans le module
        fname = BUNDLED_TEMPLATES.get(self.declaration_type)
        path = os.path.join(_MODULE_DIR, 'templates', fname or '')
        if fname and os.path.exists(path):
            with open(path, 'rb') as fh:
                return fh.read(), fname

        raise UserError(_(
            "Aucun modèle EDI « %s » n'est disponible.\n\n"
            "Importez le classeur officiel de la DGI via le menu "
            "Fichier EDI ▸ Configuration ▸ Modèles EDI."
        ) % self._type_label())

    @api.model
    def _is_valid_ifu(self, value):
        value = (value or '').strip()
        return len(value) == 13 and value.isdigit()

    def _validate_before_generation(self):
        """Contrôle la cohérence des données avant remplissage du modèle.

        Les champs obligatoires par annexe sont ceux des colonnes
        marquées « obligatoire » dans la feuille SAISIE du classeur
        DGI (voir ``edi_layouts.REQUIRED_FIELDS``)."""
        self.ensure_one()
        dtype = self.declaration_type
        errors = []
        if not self._is_valid_ifu(self.company_id.vat):
            errors.append(_(
                "- L'IFU de la société (%s) doit comporter 13 chiffres.")
                % (self.company_id.name or ''))
        if not self.line_ids:
            errors.append(_("- La déclaration ne comporte aucune ligne."))

        Line = self.env['edi.declaration.line']
        missing = {}
        bad_ifu = bad_taux = bad_nature = bad_rate = bad_period = 0
        for line in self.line_ids:
            for fname in REQUIRED_FIELDS.get(dtype, ()):
                value = line[fname]
                if isinstance(value, str):
                    value = value.strip()
                if not value:
                    missing[fname] = missing.get(fname, 0) + 1
            if dtype in IFU_REQUIRED_TYPES and not self._is_valid_ifu(line.ifu):
                bad_ifu += 1
            if dtype == 'rirf' and line.taux_retenue and \
                    round(line.taux_retenue, 4) not in RIRF_TAUX:
                bad_taux += 1
            if dtype == 'rirf' and line.period_start and line.period_end \
                    and line.period_end < line.period_start:
                bad_period += 1
            if dtype == 'dgicnss' and \
                    round(line.risk_rate or 0.0, 4) not in CNSS_RISK_RATES:
                bad_rate += 1
            if dtype in ('aib', 'tva') and not line.edi_nature:
                bad_nature += 1

        for fname, count in missing.items():
            if fname == 'edi_nature' or (fname == 'ifu'
                                         and dtype in IFU_REQUIRED_TYPES):
                continue  # message dédié ci-dessous
            errors.append(_("- %s ligne(s) sans « %s ».")
                          % (count, Line._fields[fname].string))
        if bad_ifu:
            errors.append(_(
                "- %s ligne(s) ont un IFU invalide (13 chiffres requis).")
                % bad_ifu)
        if bad_nature:
            errors.append(_(
                "- %s ligne(s) n'ont pas de nature renseignée.") % bad_nature)
        if bad_taux:
            errors.append(_(
                "- %s ligne(s) RIRF ont un taux non admis (0,10 ou 0,12).")
                % bad_taux)
        if bad_period:
            errors.append(_(
                "- %s ligne(s) RIRF ont une période de fin antérieure au "
                "début.") % bad_period)
        if bad_rate:
            errors.append(_(
                "- %s ligne(s) ont un taux de risque professionnel non "
                "admis (0 ; 0,01 ; 0,02 ; 0,03 ; 0,04).") % bad_rate)
        if errors:
            raise UserError(_(
                "Le fichier ne peut pas être généré :\n\n%s\n\n"
                "Corrigez les lignes (ou les fiches partenaires / "
                "salariés) puis relancez la génération.")
                % '\n'.join(errors))

    def _build_header_cells(self):
        """Cellules d'en-tête de la feuille SAISIE (IFU, année, mois).
        Identiques pour les six classeurs DGI."""
        self.ensure_one()
        return {
            'C9': ('str', (self.company_id.vat or '').strip()),
            'C11': ('num', self.period_year),
            'C13': ('str', MONTHS_SAISIE[int(self.period_month)]),
        }

    def _build_data_rows(self):
        """Construit la liste des lignes de données pour la feuille SAISIE
        selon la disposition propre à l'annexe (``edi_layouts``)."""
        self.ensure_one()
        return [build_row(self.declaration_type, line._edi_values())
                for line in self.line_ids]

    def action_generate_file(self):
        """Remplit le modèle .xlsm et joint le fichier résultat."""
        self.ensure_one()
        if not self.line_ids and self.state == 'draft':
            self.action_collect_lines()
        self._validate_before_generation()

        template_bytes, src_name = self._get_template_data()

        try:
            result = fill_template(
                template_bytes,
                SHEET_SAISIE,
                self._build_header_cells(),
                self._build_data_rows(),
            )
        except Exception as exc:
            raise UserError(_(
                "Le remplissage du modèle a échoué : %s") % exc)

        ext = '.xlsm' if src_name.lower().endswith('.xlsm') else '.xlsx'
        filename = "edi-annexe-%s-%s-%s%s" % (
            FILE_CODES.get(self.declaration_type,
                           self.declaration_type.upper()),
            str(self.period_month).zfill(2), self.period_year, ext)

        self.write({
            'file_data': base64.b64encode(result),
            'file_name': filename,
            'state': 'generated',
            'generation_date': fields.Datetime.now(),
            'generated_by': self.env.user.id,
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s/%s/file_data/%s?download=true' % (
                self._name, self.id, filename),
            'target': 'self',
        }

    # ------------------------------------------------------------------
    # Boutons utilitaires
    # ------------------------------------------------------------------
    def action_reset_draft(self):
        for rec in self:
            rec.line_ids.unlink()
            rec.write({
                'state': 'draft', 'file_data': False, 'file_name': False,
                'generation_date': False, 'generated_by': False,
            })
        return True

    def action_view_lines(self):
        self.ensure_one()
        return {
            'name': _("Lignes - %s") % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'edi.declaration.line',
            'view_mode': 'list,form',
            'domain': [('declaration_id', '=', self.id)],
            'context': {'default_declaration_id': self.id},
        }
