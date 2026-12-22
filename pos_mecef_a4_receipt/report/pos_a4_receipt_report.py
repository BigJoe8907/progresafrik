from odoo import models

class PosA4ReceiptReport(models.AbstractModel):
    _name = 'report.pos_mecef_a4_receipt.report_pos_a4_receipt_document'
    _description = 'POS A4 Receipt Report'

    def _get_report_values(self, docids, data=None):
        docs = self.env['pos.order'].browse(docids).with_context(lang='fr_FR')
        return {
            'doc_ids': docids,
            'doc_model': 'pos.order',
            'docs': docs,
            'lines': docs.mapped('lines'),  # Forcer le chargement des lignes
        }