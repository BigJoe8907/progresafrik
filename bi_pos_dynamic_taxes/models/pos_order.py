# -*- coding: utf-8 -*-
# Part of BrowseInfo. See LICENSE file for full copyright and licensing details.

from odoo import fields, models, api, _, tools
import logging
_logger = logging.getLogger(__name__)
from odoo.exceptions import UserError, ValidationError
import json
class PosOrderLine(models.Model):
	_inherit = 'pos.order.line'

	tax_id_include_base = fields.Char()

	@api.model
	def _load_pos_data_fields(self, config_id):
		fields = super()._load_pos_data_fields(config_id)
		fields += ['tax_id_include_base']
		return fields

class PosOrder(models.Model):
	_inherit = 'pos.order'


	@api.model
	def _get_invoice_lines_values(self, line_values, pos_order_line, *args, **kwargs):
		# Les valeurs de base viennent d'Odoo : ce module ne surcharge QUE les
		# taxes. Réimplémenter le dictionnaire complet cassait la facturation à
		# chaque évolution du coeur (signature et clés changent d'une version à
		# l'autre) — d'où *args/**kwargs et l'appel à super().
		values = super()._get_invoice_lines_values(
			line_values, pos_order_line, *args, **kwargs)
		if self.config_id.modify_taxes_line:
			tax = pos_order_line.tax_id_include_base
			converted_list = json.loads(tax) if tax else []
			cleaned_list = [item for item in converted_list if item is not None]
			values['tax_ids'] = [(6, 0, cleaned_list)]
		return values


	@api.model
	def sync_from_ui(self, orders, draft=False):
		result = super().sync_from_ui(orders)
		order_ids = [order['id'] for order in result['pos.order']]
		order_lines = result['pos.order.line']

		for rec in order_ids:
			pos_order_id = self.sudo().browse(rec)
			if pos_order_id:
				if pos_order_id.config_id.modify_taxes_line:
					for line in pos_order_id.lines:
						for data in order_lines:
							# Check if the current order line matches the POS order line
							if line.id == data.get('id'):
								tax = data.get('tax_id_include_base')
								
								# Convert the tax data into a list
								converted_list = json.loads(tax) if tax else []
								cleaned_list = [item for item in converted_list if item is not None]

								# Write the tax IDs to the line
								line.sudo().write({
									'tax_ids': [(6, 0, cleaned_list)],
									})
								# Update the line amounts after changing taxes
								line._onchange_amount_line_all()
		# Update the order totals after changing taxes
		for rec in order_ids:
			pos_order_id = self.sudo().browse(rec)
			if pos_order_id and pos_order_id.config_id.modify_taxes_line:
				pos_order_id._compute_prices()
		return result
# vim:expandtab:smartindent:tabstop=4:softtabstop=4:shiftwidth=4: