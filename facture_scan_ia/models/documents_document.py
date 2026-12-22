# -*- coding: utf-8 -*-
from odoo import models
from odoo.exceptions import UserError

from .scan_ia_mixin import TYPES_MIME_LISIBLES


class DocumentsDocument(models.Model):
    _inherit = 'documents.document'

    def action_scan_ia_facture(self):
        """Action Documents « Scanner -> facture fournisseur (IA) »."""
        return self._scan_ia_creer('account.move')

    def action_scan_ia_depense(self):
        """Action Documents « Scanner -> note de frais (IA) »."""
        return self._scan_ia_creer('hr.expense')

    def _scan_ia_creer(self, modele):
        documents = self.filtered(lambda d: d.type == 'binary' and not d.shortcut_document_id)
        refuses = (self - documents) | documents.filtered(
            lambda d: d.res_model in ('account.move', 'hr.expense')
            or (d.mimetype or '').lower() not in TYPES_MIME_LISIBLES)
        if refuses or not documents:
            raise UserError(self.env._(
                "Le scan IA ne s'applique qu'aux fichiers PDF ou image qui ne "
                "sont pas deja rattaches a une facture ou a une note de frais : "
                "%s", ", ".join(refuses.mapped('name'))))

        pieces = self.env['ir.attachment']
        for document in documents:
            if document.res_model or document.res_id:
                # Fichier deja rattache a un autre enregistrement : on travaille
                # sur une copie, le document d'origine reste en place.
                pieces |= document.attachment_id.with_context(no_document=True).copy()
            else:
                pieces |= document.attachment_id

        # no_document : le fichier a deja son document, ne pas en creer un second
        # en le rattachant a la facture ou a la note de frais.
        Modele = self.env[modele].with_context(no_document=True)
        if modele == 'account.move':
            enregistrements = Modele._scan_ia_creer_depuis_pieces(pieces, 'in_invoice')
        else:
            # La note de frais est toujours au nom de l'utilisateur : un autre
            # employe serait rembourse a sa place.
            employe = self.env.user.employee_id
            if not employe:
                raise UserError(self.env._(
                    "Aucune fiche employe n'est liee a votre utilisateur dans cette "
                    "societe : utilisez « Scanner (IA) » depuis les notes de frais "
                    "pour choisir l'employe."))
            enregistrements = Modele._scan_ia_creer_depuis_pieces(pieces, employe)

        for document, enregistrement in zip(documents, enregistrements):
            document.message_post(body=self.env._(
                "%s cree(e) par le scan IA a partir de ce document.",
                enregistrement._get_html_link()))
        return enregistrements._scan_ia_action_ouvrir()
