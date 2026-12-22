from odoo import models, fields

class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    # readonly=False rend le champ related modifiable : Odoo repercute
    # l'ecriture en cascade sur product_id.list_price, lui-meme related
    # (writable) vers product_tmpl_id.list_price. Modifier le prix de vente
    # sur la ligne d'achat met donc a jour le prix de vente du produit.
    # NB : necessite le droit d'ecriture sur les produits (groupe
    # « Products / Create »), sinon l'utilisateur aura une erreur d'acces.
    sales_price = fields.Float(
        related='product_id.list_price',
        string='Prix de vente',
        readonly=False,
        store=False,
    )
