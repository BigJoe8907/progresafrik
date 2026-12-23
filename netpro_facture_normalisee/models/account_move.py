# -*- coding: utf-8 -*-
import base64

from odoo import models

try:
    from num2words import num2words
except ImportError:  # dépendance standard d'Odoo, normalement toujours présente
    num2words = None

# Groupes de taxation définis par la DGI pour le e-MECeF.
DGI_TAX_GROUPS = {
    'A': "Exonéré",
    'B': "Taxable",
    'C': "Exportation de produits taxables",
    'D': "TVA régime d'exception",
    'E': "Régime fiscal TPS",
    'F': "Réservé",
}

# Libellés courts pour le tableau de ventilation e-MECeF.
DGI_TAX_GROUPS_SHORT = {
    'A': "Exonéré",
    'B': "Taxable",
    'C': "Export",
    'D': "Exception",
    'E': "TPS",
    'F': "Réservé",
}

# Types de facture e-MECeF (suffixe des compteurs : « 78/97 FV »).
DGI_DOC_TITLES = {
    'FV': "Facture de vente",
    'FA': "Facture d'avoir",
    'EV': "Facture de vente à l'exportation",
    'EA': "Facture d'avoir à l'exportation",
}

# Unités monétaires en toutes lettres : (singulier, pluriel, sous-unité, sous-unité pluriel).
CURRENCY_WORDS_FR = {
    'XOF': ("franc CFA", "francs CFA", None, None),
    'XAF': ("franc CFA", "francs CFA", None, None),
    'EUR': ("euro", "euros", "centime", "centimes"),
    'USD': ("dollar", "dollars", "cent", "cents"),
}

REGIME_LABELS = {'tps': "TPS", 'reel': "Réel"}


class AccountMove(models.Model):
    _inherit = 'account.move'

    # ------------------------------------------------------------------
    # Type et titre du document
    # ------------------------------------------------------------------
    def _netpro_dgi_invoice_type(self):
        """FV, FA, EV ou EA : lu sur les compteurs e-MECeF, sinon déduit de la facture."""
        self.ensure_one()
        counters = (self.secu_counters or '').split()
        if len(counters) == 2 and counters[1] in DGI_DOC_TITLES:
            return counters[1]
        is_export = any(line.taxgroup == 'C' for line in self.invoice_line_ids)
        if self.move_type == 'out_refund':
            return 'EA' if is_export else 'FA'
        return 'EV' if is_export else 'FV'

    def _netpro_doc_title(self):
        self.ensure_one()
        if self.move_type not in ('out_invoice', 'out_refund'):
            return "Facture"
        return DGI_DOC_TITLES[self._netpro_dgi_invoice_type()]

    def _netpro_report_filename(self):
        self.ensure_one()
        name = self.name if self.name and self.name != '/' else "Brouillon"
        return "%s %s" % (self._netpro_doc_title(), name.replace('/', '-'))

    # ------------------------------------------------------------------
    # Émetteur et client
    # ------------------------------------------------------------------
    def _netpro_company_info(self):
        self.ensure_one()
        company = self.company_id
        city = " ".join(filter(None, [company.zip, company.city]))
        website = (company.website or '').replace('https://', '').replace('http://', '').rstrip('/')
        ifu = company.company_ifu or company.vat
        rccm = company.company_rccm or company.company_registry
        regime = REGIME_LABELS.get(company.company_regime)
        return {
            'ifu': ifu,
            'rccm': rccm,
            'address': ", ".join(filter(None, [company.street, company.street2, city, company.country_id.name])),
            'contacts': [item for item in [
                company.phone and "Tél. %s" % company.phone,
                company.email,
                website,
            ] if item],
            'fiscal': [(label, value) for label, value in [
                ("IFU", ifu),
                ("RCCM", rccm),
                ("Régime", regime),
            ] if value],
        }

    def _netpro_client_info(self):
        self.ensure_one()
        partner = self.partner_id
        commercial = partner.commercial_partner_id
        city = " ".join(filter(None, [partner.zip, partner.city]))
        return {
            'name': commercial.name or partner.name,
            'attention': partner.name if partner != commercial and partner.name else False,
            'ifu': commercial.vat or partner.vat,
            'address': ", ".join(filter(None, [partner.street, partner.street2, city, partner.country_id.name])),
            'phone': partner.phone or commercial.phone,
            'email': partner.email or commercial.email,
        }

    # ------------------------------------------------------------------
    # Montants
    # ------------------------------------------------------------------
    def _netpro_tax_breakdown(self):
        """Montant de chaque taxe de la facture, en devise de la facture et en positif."""
        self.ensure_one()
        breakdown = {}
        for line in self.line_ids.filtered('tax_line_id'):
            tax = line.tax_line_id
            entry = breakdown.setdefault(tax.id, {
                'name': tax.invoice_label or tax.name,
                'sequence': tax.sequence,
                'amount': 0.0,
            })
            entry['amount'] += line.amount_currency * self.direction_sign
        return sorted(breakdown.values(), key=lambda entry: entry['sequence'])

    def _netpro_dgi_breakdown(self):
        """Ventilation certifiée renvoyée par le e-MECeF, groupes non nuls seulement."""
        self.ensure_one()
        groups = [
            ('A', 0, self.taa, 0, self.taa),
            ('B', self.tb, self.hab, self.vab, self.tab),
            ('C', 0, self.tac, 0, self.tac),
            ('D', self.td, self.had, self.vad, self.tad),
            ('E', 0, self.tae, 0, self.tae),
            ('F', 0, self.taf, 0, self.taf),
        ]
        return [{
            'code': code,
            'label': DGI_TAX_GROUPS_SHORT[code],
            'rate': rate,
            'base': base,
            'tax': tax,
            'total': total,
        } for code, rate, base, tax, total in groups if total]

    def _netpro_used_tax_groups(self):
        """Groupes de taxation présents sur les lignes, pour la légende sous le tableau."""
        self.ensure_one()
        codes = sorted(set(self.invoice_line_ids.filtered('taxgroup').mapped('taxgroup')))
        return [(code, DGI_TAX_GROUPS[code]) for code in codes]

    def _netpro_qr_image(self):
        """QR code e-MECeF en data URI PNG, ou False si la facture n'est pas normalisée."""
        self.ensure_one()
        if not self.secu_qrcode:
            return False
        png = self.env['ir.actions.report'].barcode('QR', self.secu_qrcode, width=264, height=264)
        return 'data:image/png;base64,%s' % base64.b64encode(png).decode()

    def _netpro_amount_in_words(self):
        """Montant TTC en toutes lettres (« Douze millions sept cent cinquante mille francs CFA »)."""
        self.ensure_one()
        currency = self.currency_id
        amount = currency.round(abs(self.amount_total))
        words = CURRENCY_WORDS_FR.get(currency.name)
        lang = self.env.context.get('lang') or self.env.lang or ''
        if not words or not lang.startswith('fr') or num2words is None:
            text = currency.amount_to_text(amount)
        else:
            unit, units, subunit, subunits = words
            integer_part = int(amount)
            fractional_part = int(round((amount - integer_part) * 10 ** currency.decimal_places))
            text = num2words(integer_part, lang='fr')
            # « un million de francs », « deux milliards d'euros »
            if integer_part >= 10 ** 6 and integer_part % 10 ** 6 == 0:
                text += " d'" if units[0] in 'aeiouy' else " de "
            else:
                text += " "
            text += units if integer_part >= 2 else unit
            if fractional_part and subunit:
                text += " et %s %s" % (
                    num2words(fractional_part, lang='fr'),
                    subunits if fractional_part >= 2 else subunit,
                )
        return text[:1].upper() + text[1:] if text else ''


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    def _netpro_tax_label(self):
        """Taxes de la ligne quand elle n'a pas encore de groupe de taxation e-MECeF."""
        self.ensure_one()
        return ", ".join(tax.invoice_label or tax.name for tax in self.tax_ids)
