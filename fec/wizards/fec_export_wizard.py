# -*- coding: utf-8 -*-
import base64
import csv
import io
from datetime import date

from odoo import _, fields, models
from odoo.exceptions import UserError


# Ordre des 20 colonnes du FEC (convention de nommage francophone OHADA
# avec colonnes Montant/Sens en fin pour faciliter la lisibilité métier).
FEC_COLUMNS = [
    'CodeJournal', 'LibJournal', 'NumEcriture', 'DateEcriture',
    'NumCompte', 'LibCompte', 'NumCompteAux', 'LibCompteAux',
    'RefPiece', 'DatePiece', 'LibEcriture',
    'MontDebit', 'MontCredit', 'LetEcriture', 'DateLetEcriture',
    'DateValid', 'MontDevise', 'CodeDevise',
    'Montant', 'Sens',
]


def _fmt_date(value):
    """Format AAAAMMJJ ; chaîne vide si None."""
    if not value:
        return ''
    if isinstance(value, str):
        return value.replace('-', '')[:8]
    return value.strftime('%Y%m%d')


def _fmt_amount(value):
    """Format décimal avec virgule (norme FEC)."""
    if value is None:
        return '0,00'
    return ('%.2f' % float(value)).replace('.', ',')


class FecExportWizard(models.TransientModel):
    _name = 'fec.export.wizard'
    _description = "Assistant d'export FEC"

    company_id = fields.Many2one(
        comodel_name='res.company',
        string="Société",
        required=True,
        default=lambda self: self.env.company,
    )
    date_from = fields.Date(
        string="Date de début",
        required=True,
        default=lambda self: date(date.today().year, 1, 1),
    )
    date_to = fields.Date(
        string="Date de fin",
        required=True,
        default=lambda self: date(date.today().year, 12, 31),
    )
    journal_ids = fields.Many2many(
        comodel_name='account.journal',
        string="Journaux",
        help="Laisser vide pour exporter tous les journaux.",
    )
    include_draft = fields.Boolean(
        string="Inclure les écritures non validées",
        default=False,
        help="Par défaut, seules les écritures comptabilisées (posted) "
             "sont exportées, conformément à la norme FEC.",
    )
    separator = fields.Selection(
        selection=[(';', "Point-virgule (;)"), ('|', "Pipe (|)"), ('\t', "Tabulation")],
        string="Séparateur",
        default=';',
        required=True,
    )

    file_data = fields.Binary(string="Fichier FEC", readonly=True, attachment=False)
    file_name = fields.Char(string="Nom du fichier", readonly=True)
    state = fields.Selection(
        selection=[('draft', "Brouillon"), ('done', "Généré")],
        default='draft',
        readonly=True,
    )

    # ------------------------------------------------------------------
    # Action principale
    # ------------------------------------------------------------------
    def action_export(self):
        self.ensure_one()
        if self.date_from > self.date_to:
            raise UserError(_("La date de début doit précéder la date de fin."))

        moves = self._get_moves()
        if not moves:
            raise UserError(_("Aucune écriture trouvée pour les critères donnés."))

        content = self._build_fec_content(moves)
        # UTF-8 BOM en tête (compatibilité Excel/outils de contrôle FEC)
        content_bytes = b'\xef\xbb\xbf' + content.encode('utf-8')

        company = self.company_id
        siren = (company.vat or company.company_registry or 'COMPANY').replace(' ', '')
        filename = "%sFEC%s.txt" % (siren, _fmt_date(self.date_to))

        self.write({
            'file_data': base64.b64encode(content_bytes),
            'file_name': filename,
            'state': 'done',
        })
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    # ------------------------------------------------------------------
    # Construction du fichier
    # ------------------------------------------------------------------
    def _get_moves(self):
        domain = [
            ('company_id', '=', self.company_id.id),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
        ]
        if self.include_draft:
            domain.append(('state', 'in', ('draft', 'posted')))
        else:
            domain.append(('state', '=', 'posted'))

        if self.journal_ids:
            domain.append(('journal_id', 'in', self.journal_ids.ids))

        return self.env['account.move'].search(domain, order='date, name, id')

    def _build_fec_content(self, moves):
        buf = io.StringIO()
        writer = csv.writer(
            buf,
            delimiter=self.separator,
            quoting=csv.QUOTE_MINIMAL,
            lineterminator='\r\n',
        )
        writer.writerow(FEC_COLUMNS)

        for move in moves:
            for line in move.line_ids.sorted(lambda l: (l.date, l.id)):
                writer.writerow(self._line_to_row(move, line))
        return buf.getvalue()

    def _line_to_row(self, move, line):
        partner = line.partner_id
        account = line.account_id
        journal = move.journal_id

        # Comptes auxiliaires : on les remonte si le compte est de type
        # créance / dette client ou fournisseur ET qu'un partenaire est lié.
        # Sinon (pas d'auxiliaire applicable), on recopie le compte général
        # pour ne jamais laisser ces colonnes vides.
        is_aux = account.account_type in ('asset_receivable', 'liability_payable')
        if is_aux and partner:
            # Référence partenaire (ref si présente, sinon ID préfixé)
            comp_aux_num = partner.ref or ('P%s' % partner.id)
            comp_aux_lib = partner.name or ''
        else:
            comp_aux_num = account.code or ''
            comp_aux_lib = account.name or ''

        # Lettrage : on privilégie le champ FEC d'origine s'il existe,
        # sinon on tente le full_reconcile_id Odoo
        ecriture_let = line.fec_ecriture_let or ''
        date_let = line.fec_date_let
        if not ecriture_let and line.full_reconcile_id:
            # Le modèle account.full.reconcile n'expose pas de champ ``name``
            # à partir d'Odoo 17/18 ; on construit un code court et stable
            # à partir de l'ID, conforme à l'usage de la colonne EcritureLet.
            ecriture_let = 'L%s' % line.full_reconcile_id.id
            # date du lettrage = max des dates des lignes lettrées
            recon_lines = line.full_reconcile_id.reconciled_line_ids
            if recon_lines:
                date_let = max(recon_lines.mapped('date'))

        currency = line.currency_id
        company_currency = self.company_id.currency_id
        debit = line.debit or 0.0
        credit = line.credit or 0.0

        # Sens : D si la ligne est au débit, C si au crédit.
        # En comptabilité Odoo, une ligne a soit un débit soit un crédit (l'autre = 0).
        sens = 'D' if debit >= credit else 'C'
        # Montant absolu (toujours positif)
        montant_abs = debit if sens == 'D' else credit

        # Montant en devise : toujours en valeur absolue (pas de signe négatif).
        # - Si la ligne porte une devise différente de la société : on utilise
        #   abs(line.amount_currency).
        # - Sinon : on reprend simplement le montant absolu en devise société.
        if currency and currency != company_currency:
            mont_devise = _fmt_amount(abs(line.amount_currency or 0.0))
            id_devise = currency.name
        else:
            mont_devise = _fmt_amount(montant_abs)
            id_devise = (currency or company_currency).name or ''

        return [
            journal.code or '',
            journal.name or '',
            move.fec_ecriture_num or move.name or '',
            _fmt_date(move.date),
            account.code or '',
            account.name or '',
            comp_aux_num,
            comp_aux_lib,
            move.fec_piece_ref or move.ref or move.name or '',
            _fmt_date(move.invoice_date or move.date),
            line.name or move.ref or '',
            _fmt_amount(debit),
            _fmt_amount(credit),
            ecriture_let,
            _fmt_date(date_let) if date_let else '',
            _fmt_date(move.date),  # ValidDate ≈ date d'écriture validée
            mont_devise,
            id_devise,
            _fmt_amount(montant_abs),
            sens,
        ]
