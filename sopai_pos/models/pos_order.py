# -*- coding: utf-8 -*-
from odoo import api, fields, models


class PosOrder(models.Model):
    _inherit = 'pos.order'

    # Billetage saisi en caisse au paiement espèces (texte « N x DENOM CFA »,
    # même format que le billetage d'ouverture/clôture) : coupures REÇUES du
    # client, et coupures de MONNAIE rendue (proposées par le système).
    sopai_received_billetage = fields.Text(
        string="Billetage reçu (espèces)", copy=False)
    sopai_change_billetage = fields.Text(
        string="Billetage monnaie rendue", copy=False)

    @api.model
    def _load_pos_data_fields(self, config_id):
        fields_list = super()._load_pos_data_fields(config_id)
        # En Odoo 19, une liste vide renvoyée par _load_pos_data_fields signifie
        # « charger TOUS les champs » (read([])). Le core pos.order renvoie [].
        # Il ne faut donc PAS la transformer en liste restrictive : sinon
        # pos.order ne charge plus que ces 2 champs, perd `lines`/`state`/... et
        # la caisse plante (_computeAllPrices : lines.map sur undefined). Quand
        # la liste est vide, les champs billetage sont déjà chargés par read([]).
        if fields_list:
            for f in ('sopai_received_billetage', 'sopai_change_billetage'):
                if f not in fields_list:
                    fields_list.append(f)
        return fields_list
