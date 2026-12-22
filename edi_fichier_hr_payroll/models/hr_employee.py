# -*- coding: utf-8 -*-
from odoo import fields, models

from odoo.addons.edi_fichier.models.edi_constants import (
    CNSS_CONTRACT_NATURES, CNSS_DEFAULT_CONTRACT_NATURE,
)


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    edi_ifu = fields.Char(
        string="IFU (DGI)", size=13,
        groups="hr.group_hr_user",
        help="Identifiant Fiscal Unique du salarié (13 chiffres), "
             "reporté dans la déclaration commune DGI-CNSS.\n"
             "À laisser vide lorsque PaieBénin est installé : la "
             "déclaration reprend alors le « N° IFU » de la fiche de paie, "
             "qui est l'endroit où la paie le tient et l'imprime. "
             "Renseigné ici, il prime — c'est une correction explicite.")
    edi_cnss_contract_nature = fields.Selection(
        selection=CNSS_CONTRACT_NATURES,
        string="Nature du contrat (CNSS)",
        default=CNSS_DEFAULT_CONTRACT_NATURE,
        groups="hr.group_hr_user",
        help="Valeur de la colonne « Type de contrat » de la déclaration "
             "commune DGI-CNSS (liste officielle du classeur DGI). Elle "
             "détermine les cotisations calculées par le classeur "
             "(prestations familiales, assurance vieillesse).")
