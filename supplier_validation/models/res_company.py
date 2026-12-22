# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    supplier_validation_enabled = fields.Boolean(
        string="Activer la validation des fournisseurs", default=False,
        help="Si coché, tout nouveau fournisseur doit être soumis puis "
             "validé par un Directeur avant de pouvoir être utilisé sur un "
             "bon de commande ou une facture de cette société. Sinon, la "
             "création d'un fournisseur ne déclenche aucun circuit de "
             "validation et aucun blocage.")
    supplier_strict_segregation = fields.Boolean(
        string="Demandeur ≠ valideur (fournisseurs)", default=True,
        help="Si coché, la personne qui a créé la fiche fournisseur ou qui "
             "l'a soumise pour validation ne peut pas la valider elle-même. "
             "À décocher uniquement si la société ne compte qu'un seul "
             "profil habilité.")
    supplier_require_identification = fields.Boolean(
        string="Exiger l'identification complète", default=True,
        help="Si coché, la soumission d'un fournisseur pour validation exige "
             "IFU, RCCM, adresse, téléphone, catégorie et conditions de "
             "paiement. Les fournisseurs marqués « informel / marché » sont "
             "dispensés d'IFU et de RCCM.")
