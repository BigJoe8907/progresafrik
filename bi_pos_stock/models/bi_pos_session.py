# -*- coding: utf-8 -*-
# Part of BrowseInfo. See LICENSE file for full copyright and licensing details.

from odoo import models, api, _


class ProductProduct(models.Model):
    _inherit = 'product.product'

    @api.model
    def _load_pos_data_fields(self, config_id):
        if isinstance(config_id, int):
            config = self.env['pos.config'].browse(config_id)
        else:
            config = config_id
        fields_list = super(ProductProduct, self)._load_pos_data_fields(config)
        fields_list += ['virtual_available', 'type', 'is_storable',
                        'qty_available', 'incoming_qty', 'outgoing_qty', 'quant_text']
        return fields_list


class PosSession(models.Model):
    _inherit = 'pos.session'
    
    def _load_pos_data_models(self, config_id):
        res = super()._load_pos_data_models(config_id)
        res.append('stock.location')
        return res

    
class StockLocation(models.Model):
    _inherit ='stock.location'
    
    @api.model
    def _load_pos_data_domain(self, data):
        return [('id', '=', self.id)]

    @api.model
    def _load_pos_data_fields(self,config_id):
        return ['id','name']
    
    @api.model
    def _load_pos_data_search_read(self, data, config):
        read_records = self.search([])
        read_data = read_records.read(self._load_pos_data_fields(config))
        for rec in read_data:
            if rec.get('name'):
                rec['name'] = rec['name']
        return read_data
