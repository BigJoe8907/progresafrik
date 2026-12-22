# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class PosPaymentMethod(models.Model):
    _inherit = 'pos.payment.method'

    is_acompte = fields.Boolean(
        string="Imputation d'acompte",
        help="Ce mode de paiement ne reçoit pas d'argent : il impute un "
             "acompte déjà versé par le client. Son compte d'encaissements en "
             "attente doit être le compte d'avances clients (419100), pour que "
             "la clôture de session solde l'avance. « Identifier le client » "
             "est imposé : sans lui, la clôture agrège toutes les imputations "
             "en une ligne sans client, impossible à lettrer avec les acomptes "
             "versés.")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('is_acompte'):
                vals['split_transactions'] = True
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('is_acompte') or (
                'split_transactions' in vals and not vals['split_transactions']
                and any(m.is_acompte for m in self)):
            vals = dict(vals, split_transactions=True)
        return super().write(vals)

    @api.constrains('is_acompte', 'is_cash_count', 'outstanding_account_id',
                    'split_transactions')
    def _check_acompte_method(self):
        for method in self.filtered('is_acompte'):
            if not method.split_transactions:
                # create/write forcent deja la case ; cette contrainte couvre
                # les ecritures qui les contournent (import de donnees, SQL).
                # Sans elle, la cloture agrege les imputations en une ligne
                # sans client et le lettrage du 419100 ne trouve jamais la
                # contrepartie des acomptes verses.
                raise ValidationError(_(
                    "Le mode de paiement « %s » impute des acomptes : "
                    "« Identifier le client » doit rester coché. Sans lui, la "
                    "clôture agrège toutes les imputations en une seule ligne "
                    "sans client, impossible à lettrer avec les acomptes "
                    "versés.", method.display_name))
            if method.is_cash_count:
                raise ValidationError(_(
                    "Le mode de paiement « %s » impute des acomptes : il ne "
                    "peut pas être un mode espèces (aucun argent n'entre en "
                    "caisse au retrait de la commande).", method.display_name))
            if not method.outstanding_account_id:
                raise ValidationError(_(
                    "Renseignez le compte d'encaissements en attente du mode "
                    "de paiement « %s » : ce doit être le compte d'avances "
                    "clients (419100), sinon la clôture de session ne soldera "
                    "pas l'acompte.", method.display_name))

    @api.model
    def _load_pos_data_fields(self, config_id):
        fields_list = super()._load_pos_data_fields(config_id)
        # Une liste vide signifie « tous les champs » : ne pas la transformer
        # en liste restrictive (cf. sopai_pos/models/pos_order.py).
        if fields_list and 'is_acompte' not in fields_list:
            fields_list.append('is_acompte')
        return fields_list
