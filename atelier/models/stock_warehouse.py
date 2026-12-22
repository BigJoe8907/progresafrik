# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class StockWarehouse(models.Model):
    _inherit = 'stock.warehouse'

    # Utilisateurs autorisés côté atelier (émetteur)
    atelier_producer_ids = fields.Many2many(
        'res.users', 'atelier_wh_producer_rel', 'warehouse_id', 'user_id',
        string="Déclarants de production",
        help="Utilisateurs autorisés à valider les fiches de production de cet "
             "atelier. Vide = tout le monde.")
    atelier_sender_ids = fields.Many2many(
        'res.users', 'atelier_wh_sender_rel', 'warehouse_id', 'user_id',
        string="Expéditeurs vers la boutique",
        help="Utilisateurs autorisés à envoyer les livraisons de cet atelier "
             "vers la boutique. Vide = tout le monde.")
    # Utilisateurs autorisés côté boutique (destination)
    boutique_receiver_ids = fields.Many2many(
        'res.users', 'atelier_wh_receiver_rel', 'warehouse_id', 'user_id',
        string="Réceptionnaires boutique",
        help="Utilisateurs autorisés à valider la réception des livraisons dans "
             "cette boutique. Vide = tout le monde.")

    def _assert_user_allowed(self, kind):
        """Bloque l'action si l'utilisateur courant n'est pas autorisé sur cet
        entrepôt. Liste vide = aucune restriction."""
        self.ensure_one()
        field, label = {
            'producer': ('atelier_producer_ids', "déclarer la production"),
            'sender': ('atelier_sender_ids', "envoyer des livraisons"),
            'receiver': ('boutique_receiver_ids', "réceptionner les livraisons"),
        }[kind]
        allowed = self[field]
        user = self.env.user
        if allowed and user not in allowed and not user.has_group('base.group_system'):
            raise UserError(_(
                "Vous n'êtes pas autorisé à %(a)s pour l'entrepôt « %(w)s ». "
                "Contactez un responsable pour être ajouté à la liste.",
                a=label, w=self.display_name))
