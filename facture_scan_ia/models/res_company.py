# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    scan_ia_email_factures = fields.Boolean(
        string="Lire par IA les factures recues par e-mail",
        default=True,
        help="Les factures PDF envoyees a l'adresse e-mail d'un journal d'achat "
             "sont lues par le scan IA (et non par l'OCR d'Odoo).")
    scan_ia_email_depenses = fields.Boolean(
        string="Lire par IA les justificatifs recus par e-mail",
        default=True,
        help="Les justificatifs envoyes a l'adresse e-mail des notes de frais "
             "sont lus par le scan IA (et non par l'OCR d'Odoo).")
    scan_ia_decouper_pdf = fields.Boolean(
        string="Decouper les PDF qui contiennent plusieurs documents",
        default=True,
        help="Une pile de factures ou de recus scannee en un seul PDF donne un "
             "brouillon par document, d'apres le decoupage indique par l'IA.")
    scan_ia_verification_dgi = fields.Boolean(
        string="Verifier les factures normalisees aupres de la DGI",
        default=True,
        help="Une facture fournisseur ou un justificatif de note de frais qui "
             "porte un code MECeF est verifie sur la plateforme SyGMEF de la "
             "DGI. Tant que la DGI ne l'a pas confirme, la facture ne peut pas "
             "etre validee (la note de frais, approuvee), sauf derogation d'un "
             "responsable.")
    scan_ia_apprentissage = fields.Boolean(
        string="Proposer des regles a partir des corrections",
        default=True,
        help="A la validation d'une facture scannee, chaque compte ou taxe "
             "corrige par le comptable donne une regle proposee, a valider.")
