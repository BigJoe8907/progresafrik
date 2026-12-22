# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import AccessError

from .stock_move_line import check_backdate


class StockQuant(models.Model):
    _inherit = 'stock.quant'

    date_backdating = fields.Datetime(
        string="Date d'effet (antidatage)",
        help="Si renseignee, l'ajustement d'inventaire generera un mouvement "
             "de stock a cette date. La quantite comptee devient le stock "
             "a cette date (ecart calcule par rapport au stock historique).",
    )

    @api.onchange('date_backdating')
    def _onchange_date_backdating(self):
        check_backdate(self.date_backdating)

    @api.model
    def _get_inventory_fields_write(self):
        res = super()._get_inventory_fields_write()
        res += ['date_backdating']
        return res

    def _get_historical_qty(self, product, location, at_date):
        """Calcule la quantite historique d'un produit dans un emplacement
        a une date donnee : somme des moves done IN - OUT jusqu'a at_date."""
        Move = self.env['stock.move']
        in_qty = sum(Move.search([
            ('state', '=', 'done'),
            ('product_id', '=', product.id),
            ('location_dest_id', '=', location.id),
            ('location_id', '!=', location.id),
            ('date', '<=', at_date),
        ]).mapped('product_qty'))
        out_qty = sum(Move.search([
            ('state', '=', 'done'),
            ('product_id', '=', product.id),
            ('location_id', '=', location.id),
            ('location_dest_id', '!=', location.id),
            ('date', '<=', at_date),
        ]).mapped('product_qty'))
        return in_qty - out_qty

    def _apply_one_backdated_inventory(self, quant):
        """Cree un move antidate pour ajuster le stock du quant a sa quantite
        comptee, base sur (counted - historical_qty_at_backdate)."""
        backdate = quant.date_backdating
        check_backdate(backdate)
        counted = quant.inventory_quantity
        historical = self._get_historical_qty(
            quant.product_id, quant.location_id, backdate
        )
        diff = counted - historical
        if abs(diff) < 1e-6:
            quant.write({
                'inventory_quantity': 0,
                'inventory_quantity_set': False,
                'date_backdating': False,
            })
            return

        Move = self.env['stock.move']
        MoveLine = self.env['stock.move.line']
        loc_inventory = self.env.ref('stock.location_inventory', raise_if_not_found=False)
        if not loc_inventory:
            loc_inventory = self.env['stock.location'].search(
                [('usage', '=', 'inventory')], limit=1
            )

        if diff > 0:
            src, dest, qty = loc_inventory, quant.location_id, diff
        else:
            src, dest, qty = quant.location_id, loc_inventory, -diff

        move_vals = {
            'product_id': quant.product_id.id,
            'product_uom_qty': qty,
            'location_id': src.id,
            'location_dest_id': dest.id,
            'company_id': quant.company_id.id,
            'date': backdate,
            'origin': _('Inventaire antidate %s - %s') % (
                backdate.strftime('%d/%m/%Y'),
                quant.product_id.display_name,
            ),
        }
        move = Move.with_context(
            date_backdating=backdate,
            force_period_date=backdate.date(),
        ).create(move_vals)
        move._action_confirm()
        move._action_assign()
        for ml in move.move_line_ids:
            ml.quantity = qty
        if not move.move_line_ids:
            ml_vals = {
                'move_id': move.id,
                'product_id': quant.product_id.id,
                'quantity': qty,
                'location_id': src.id,
                'location_dest_id': dest.id,
                'date': backdate,
                'date_backdating': backdate,
            }
            # Compatibilite : selon la version d'Odoo, le champ UdM
            # peut s'appeler product_uom_id ou ne pas exister sur ML
            if 'product_uom_id' in MoveLine._fields:
                ml_vals['product_uom_id'] = quant.product_id.uom_id.id
            MoveLine.with_context(
                date_backdating=backdate,
                force_period_date=backdate.date(),
            ).create(ml_vals)
        else:
            move.move_line_ids.write({'date_backdating': backdate})

        # En Odoo 17+/19, il faut marquer le move comme "picked" sinon
        # _action_done() l'annule. On force aussi la quantite traitee.
        move_write_vals = {}
        if 'picked' in move._fields:
            move_write_vals['picked'] = True
        if 'quantity' in move._fields:
            move_write_vals['quantity'] = qty
        if move_write_vals:
            move.write(move_write_vals)

        move.with_context(
            date_backdating=backdate,
            force_period_date=backdate.date(),
        )._action_done()

        # APRES super : forcer la date partout
        move.write({'date': backdate})
        move.move_line_ids.write({'date': backdate})

        # SVL
        if 'stock.valuation.layer' in self.env.registry.models:
            layers = self.env['stock.valuation.layer'].search([
                ('stock_move_id', '=', move.id),
            ])
            if layers:
                self.env.cr.execute(
                    "UPDATE stock_valuation_layer SET create_date = %s WHERE id IN %s",
                    (backdate, tuple(layers.ids)),
                )
            am_ids = layers.mapped('account_move_id').ids
            if am_ids:
                self.env['account.move'].browse(am_ids).filtered(
                    lambda m: m.state == 'draft'
                ).write({'date': backdate.date()})

        # Reset le quant
        quant.write({
            'inventory_quantity': 0,
            'inventory_quantity_set': False,
            'date_backdating': False,
        })

    def _apply_inventory(self, date=None):
        """Override : separer les quants antidates des autres.
        En Odoo 19, _apply_inventory accepte un argument 'date' optionnel."""
        quants_backdated = self.filtered('date_backdating')
        quants_normal = self - quants_backdated

        if quants_backdated and not self.env.user.has_group(
            'stock_backdate_alerts.group_stock_backdate'
        ):
            raise AccessError(_(
                "Vous n'avez pas le droit d'antidater des operations de stock. "
                "Contactez votre administrateur (groupe 'Stock / Antidatage')."
            ))

        result = True
        if quants_normal:
            result = super(StockQuant, quants_normal)._apply_inventory(date=date)

        for quant in quants_backdated:
            self._apply_one_backdated_inventory(quant)

        return result
