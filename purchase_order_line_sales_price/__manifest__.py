{
    'name': 'Prix de vente sur les lignes d\'achat',
    'version': '1.1',
    'category': 'Inventory/Purchase',
    'summary': 'Affiche et modifie le prix de vente du produit depuis les lignes de commande d\'achat.',
    'description': """
Ajoute une colonne 'Prix de vente' dans les lignes de commande d'achat.

L'acheteur y voit le prix de vente actuel du produit et peut le modifier
directement : la valeur saisie mettra a jour le prix de vente du produit
(product.template.list_price) a l'enregistrement de la commande.

Prerequis : l'utilisateur doit avoir le droit d'ecriture sur les produits
(groupe « Products / Create »), sinon la modification leve une erreur d'acces.
    """,
    'author': 'José HOUNNAHO',
    'depends': ['purchase'],
    'data': [
        'views/purchase_order_views.xml',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
