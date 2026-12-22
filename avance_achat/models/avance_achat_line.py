# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare


class AvanceAchatLine(models.Model):
    _name = 'avance.achat.line'
    _description = "Detail d'un achat direct"
    _order = 'avance_id, sequence, id'

    avance_id = fields.Many2one('avance.achat', string="Avance",
                                required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one('product.product', string="Article")
    name = fields.Char(string="Designation", required=True)
    quantity = fields.Float(string="Quantite confirmee", default=1.0,
                            required=True, digits='Product Unit of Measure',
                            help="Quantite retenue par le demandeur, puis "
                                 "ajustee a la quantite reellement achetee.")
    product_uom_id = fields.Many2one('uom.uom', string="Unite", required=True)
    price_unit = fields.Float(string="Prix unitaire", required=True,
                              digits='Product Price')
    price_subtotal = fields.Monetary(
        string="Montant", compute='_compute_price_subtotal', store=True,
        currency_field='currency_id')
    partner_id = fields.Many2one(
        'res.partner', string="Fournisseur",
        help="Fournisseur identifie. A defaut, renseignez le lieu d'achat.")
    purchase_place = fields.Char(
        string="Lieu d'achat",
        help="Marche, quartier ou point de vente lorsque le vendeur n'est "
             "pas identifiable.")
    purchase_date = fields.Date(string="Date d'achat")

    # --- Suivi reception / facturation -----------------------------------
    move_ids = fields.One2many('stock.move', 'avance_line_id',
                               string="Mouvements de stock", readonly=True)
    bill_line_ids = fields.One2many(
        'account.move.line', 'avance_line_id',
        string="Lignes de facture", readonly=True)
    qty_received = fields.Float(
        string="Recu", compute='_compute_qty_received', store=True,
        digits='Product Unit of Measure',
        help="Quantite reellement entree en stock, issue de la validation "
             "de la reception.")
    qty_invoiced = fields.Float(
        string="Facture", compute='_compute_qty_invoiced', store=True,
        digits='Product Unit of Measure',
        help="Quantite deja portee sur une facture fournisseur rattachee a "
             "cette demande.")
    amount_invoiced = fields.Monetary(
        string="Montant facture", compute='_compute_qty_invoiced', store=True,
        currency_field='currency_id')
    currency_id = fields.Many2one(
        'res.currency', related='avance_id.currency_id', readonly=True)
    company_id = fields.Many2one(
        'res.company', related='avance_id.company_id', store=True,
        readonly=True)

    # --- Indicateurs du reapprovisionnement pilote -----------------------
    # Lus directement dans l'analyse : celle-ci est mise a jour en place a
    # chaque recalcul, jamais supprimee, donc le lien reste valide et les
    # valeurs affichees sont toujours les plus recentes.
    reappro_id = fields.Many2one(
        'reappro.analysis', string="Analyse de reapprovisionnement",
        compute='_compute_reappro', store=True, readonly=True,
        ondelete='set null')
    abc_class = fields.Selection(
        related='reappro_id.abc_class', string="Classe ABC", readonly=True)
    demand_profile = fields.Selection(
        related='reappro_id.demand_profile', string="Profil de demande",
        readonly=True)
    reappro_alert = fields.Selection(
        related='reappro_id.alert', string="Alerte reappro", readonly=True)
    qty_available = fields.Float(
        related='reappro_id.qty_available', string="Stock disponible",
        readonly=True)
    safety_stock = fields.Float(
        related='reappro_id.safety_stock', string="Stock de securite",
        readonly=True)
    qty_to_order = fields.Float(
        related='reappro_id.qty_to_order', string="Qte a commander",
        readonly=True)

    @api.depends('product_id', 'company_id')
    def _compute_reappro(self):
        """Rattache la ligne a l'analyse de reapprovisionnement de l'article.

        Le rattachement se fait aussi pour les lignes saisies a la main :
        l'information est utile au valideur quelle que soit l'origine de la
        demande. A defaut d'entrepot sur l'avance, on retient l'analyse la
        plus recente pour l'article.
        """
        Analysis = self.env['reappro.analysis'].sudo()
        for line in self:
            if not line.product_id:
                line.reappro_id = False
                continue
            domain = [('product_id', '=', line.product_id.id)]
            if line.company_id:
                domain.append(('company_id', '=', line.company_id.id))
            line.reappro_id = Analysis.search(
                domain, order='compute_date desc, id desc', limit=1)

    @api.depends('quantity', 'price_unit')
    def _compute_price_subtotal(self):
        for line in self:
            line.price_subtotal = line.quantity * line.price_unit

    @api.depends('move_ids.state', 'move_ids.quantity', 'move_ids.picked',
                 'quantity', 'avance_id.state')
    def _compute_qty_received(self):
        """Quantite recue : celle des mouvements de stock termines.

        Les articles non stockables ne passent par aucune reception : ils
        sont reputes recus des que la demande est receptionnee."""
        for line in self:
            moves = line.move_ids.filtered(lambda m: m.state == 'done')
            if moves:
                line.qty_received = sum(moves.mapped('quantity'))
            elif not line._is_storable() \
                    and line.avance_id.state in ('received', 'closed'):
                line.qty_received = line.quantity
            else:
                line.qty_received = 0.0

    @api.depends('bill_line_ids.quantity', 'bill_line_ids.price_subtotal',
                 'bill_line_ids.parent_state', 'bill_line_ids.move_id.move_type')
    def _compute_qty_invoiced(self):
        """Quantite et montant deja factures : les avoirs viennent en
        deduction, les factures annulees ne comptent pas."""
        for line in self:
            qty = amount = 0.0
            for bill_line in line.bill_line_ids:
                if bill_line.parent_state == 'cancel':
                    continue
                sign = -1 if bill_line.move_id.move_type == 'in_refund' else 1
                qty += sign * bill_line.quantity
                amount += sign * bill_line.price_subtotal
            line.qty_invoiced = qty
            line.amount_invoiced = amount

    @api.onchange('product_id')
    def _onchange_product_id(self):
        for line in self:
            if not line.product_id:
                continue
            line.name = line.product_id.display_name
            line.product_uom_id = line.product_id.uom_id
            if not line.price_unit:
                line.price_unit = line.product_id.standard_price

    @api.constrains('quantity', 'price_unit')
    def _check_positive(self):
        """Jamais de valeur negative. En brouillon, une ligne sans quantite
        n'a pas de sens : on la supprime. Une fois la demande engagee, la
        quantite nulle est le seul moyen de retirer un article sans perdre
        la trace de la correction, et le prix nul reste possible (article
        offert, prix a preciser) : l'assistant de correction le signale."""
        for line in self:
            if line.quantity < 0:
                raise ValidationError(_(
                    "Ligne « %(l)s » : la quantite ne peut pas etre "
                    "negative.", l=line.name or '?'))
            if line.quantity == 0 and line.avance_id.state == 'draft':
                raise ValidationError(_(
                    "Ligne « %(l)s » : la quantite doit etre positive. Les "
                    "lignes globales sans detail ne sont pas acceptees.",
                    l=line.name or '?'))
            if line.price_unit < 0:
                raise ValidationError(_(
                    "Ligne « %(l)s » : le prix unitaire ne peut pas etre "
                    "negatif.", l=line.name or '?'))

    def _sync_receipt(self):
        """Aligne la reception en attente sur la quantite confirmee.

        Les mouvements termines ne sont jamais retouches : seul le reste a
        recevoir bouge. Trois cas :

        * plus rien a recevoir (quantite ramenee a ce qui est deja recu, ou
          a zero) : le mouvement ouvert est annule ;
        * un mouvement ouvert : sa quantite devient le reste a recevoir ;
        * aucun mouvement ouvert : le reste est ajoute a la reception encore
          ouverte de la demande, ou a une nouvelle reception en attente.

        Renvoie les receptions creees a cette occasion.
        """
        created = self.env['stock.picking']
        for line in self:
            avance = line.avance_id
            if avance.state not in ('approved', 'received'):
                # Pas encore de reception (elle nait a l'autorisation) ou
                # demande terminee.
                continue
            rounding = line.currency_id.rounding or 0.01
            open_moves = line.move_ids.filtered(
                lambda m: m.state not in ('done', 'cancel'))
            remaining = 0.0
            if line._is_storable():
                remaining = line.quantity - line.qty_received
            if float_compare(remaining, 0.0,
                             precision_rounding=rounding) <= 0:
                if open_moves:
                    open_moves.sudo()._action_cancel()
                continue
            if len(open_moves) > 1:
                avance.message_post(body=_(
                    "La ligne « %(l)s » porte plusieurs mouvements de stock "
                    "ouverts : ajustez les quantites directement sur la "
                    "reception.", l=line.name))
                continue
            if open_moves:
                open_moves.sudo().write({'product_uom_qty': remaining})
                continue
            picking, is_new = avance._add_receipt_moves({line: remaining})
            if is_new:
                created |= picking
        return created

    def _prepare_bill_line_vals(self, quantity):
        """Ligne de facture fournisseur pour la quantite restant a facturer."""
        self.ensure_one()
        vals = {
            'name': self.name,
            'quantity': quantity,
            'price_unit': self.price_unit,
            'avance_line_id': self.id,
        }
        if self.product_id:
            vals['product_id'] = self.product_id.id
            vals['product_uom_id'] = self.product_uom_id.id
        return vals

    def _is_storable(self):
        """L'article donne-t-il lieu a une entree en stock ?"""
        self.ensure_one()
        product = self.product_id
        if not product:
            return False
        if 'is_storable' in product._fields:
            return product.is_storable
        return product.type == 'product'
