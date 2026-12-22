# -*- coding: utf-8 -*-
"""Aide comptable des invendus : pièces OD, analytique, sous-emplacements.

Schéma d'écritures (mail comptable, provisoire — validation CAC attendue) :
- Remise en vente : Dr 361100 / Cr 361000 (reclassement, pas de charge)
- Transformation  : Dr 361200 / Cr 361000 (reclassement au traitement atelier)
- Don             : Dr 658100 / Cr 361000 (charge, sortie définitive)
- Destruction     : Dr 658200|658210|658220 (selon cause) / Cr 361000
- Conso en prod   : Dr 361300 / Cr 361200
- Écart           : Dr 736190 / Cr 361000 (perte) — inverse si surplus
Valorisation au coût standard du produit.
"""
from odoo import _, fields, models

# Causes d'invendus (axe analytique « Cause » + choix du compte de perte)
CAUSES = [
    ('surproduction', "Surproduction"),
    ('defaut_qualite', "Défaut qualité"),
    ('peremption', "Péremption"),
    ('casse', "Casse"),
    ('retour_client', "Retour client"),
    ('erreur_fabrication', "Erreur de fabrication"),
]

DESTINATION_LABELS = {
    'resell': "Remise en vente",
    'donation': "Don",
    'transform': "Transformation",
    'destroy': "Destruction",
    'ecart': "Écart",
}

ANALYTIC_PLANS = {
    'destination': 'sopai_invendus.analytic_plan_destination',
    'pos': 'sopai_invendus.analytic_plan_point_de_vente',
    'famille': 'sopai_invendus.analytic_plan_famille',
    'cause': 'sopai_invendus.analytic_plan_cause',
}


class SopaiInvendusAccountMixin(models.AbstractModel):
    _name = 'sopai.invendus.account.mixin'
    _description = "Aide comptable invendus (OD, analytique, emplacements)"

    # ------------------------------------------------------------- Stock
    def _force_done(self, picking):
        """Confirme et valide un transfert avec la quantité demandée."""
        picking.action_confirm()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking.with_context(skip_backorder=True,
                             cancel_backorder=True)._action_done()
        return picking

    def _invendus_make_picking(self, picking_type, src, dest, items, origin=None):
        """Crée et valide un transfert interne. items : (product, uom, qty)."""
        now = fields.Datetime.now()
        moves = [(0, 0, {
            'product_id': product.id, 'product_uom_qty': qty,
            'product_uom': uom.id, 'location_id': src.id,
            'location_dest_id': dest.id, 'company_id': self.company_id.id,
            'date': now,
        }) for product, uom, qty in items if qty > 0]
        if not moves:
            return False
        picking = self.env['stock.picking'].create({
            'picking_type_id': picking_type.id,
            'location_id': src.id, 'location_dest_id': dest.id,
            'origin': origin or (self.name if 'name' in self._fields else False),
            'company_id': self.company_id.id, 'move_ids': moves,
        })
        return self._force_done(picking)

    def _invendus_get_subloc(self, parent_location, name):
        """Sous-emplacement interne (créé au besoin) sous parent_location."""
        Location = self.env['stock.location'].sudo()
        loc = Location.search([
            ('location_id', '=', parent_location.id),
            ('name', '=', name)], limit=1)
        if not loc:
            loc = Location.create({
                'name': name, 'location_id': parent_location.id,
                'usage': 'internal',
                'company_id': parent_location.company_id.id or False,
            })
        return loc

    # --------------------------------------------------------- Analytique
    def _invendus_analytic_account(self, plan_key, name):
        """Compte analytique (créé au besoin) dans le plan donné."""
        if not name:
            return self.env['account.analytic.account']
        plan = self.env.ref(ANALYTIC_PLANS[plan_key], raise_if_not_found=False)
        if not plan:
            return self.env['account.analytic.account']
        Analytic = self.env['account.analytic.account'].sudo()
        acc = Analytic.search([
            ('plan_id', '=', plan.id), ('name', '=', name)], limit=1)
        if not acc:
            acc = Analytic.create({'name': name, 'plan_id': plan.id})
        return acc

    def _invendus_analytic_distribution(self, destination=None, pos=None,
                                        famille=None, cause=None):
        """Distribution analytique combinant les 4 axes (100 %)."""
        ids = []
        for plan_key, name in (('destination', destination), ('pos', pos),
                               ('famille', famille), ('cause', cause)):
            acc = self._invendus_analytic_account(plan_key, name)
            if acc:
                ids.append(str(acc.id))
        return {','.join(ids): 100.0} if ids else False

    # ----------------------------------------------------------- Écritures
    def _invendus_std_value(self, company, product, qty):
        return company.currency_id.round(
            (product.standard_price or 0.0) * (qty or 0.0))

    def _invendus_post_od(self, company, date, ref, items, atelier=None):
        """Crée et comptabilise une pièce OD.

        items : liste de dicts {debit_account, credit_account, amount,
        label, analytic} — une paire de lignes équilibrées par item.
        atelier : entrepôt atelier rattaché (pour la restriction de visibilité
        par atelier) ; None pour une pièce de niveau boutique.
        Retourne le move (ou vide si rien à comptabiliser / config absente).
        """
        Move = self.env['account.move']
        journal = company.invendus_journal_id
        if not journal:
            self.message_post(body=_(
                "Écritures d'invendus NON générées : journal OD non configuré "
                "(Inventaire → Configuration → Comptabilité des invendus)."))
            return Move
        lines = []
        for it in items:
            amount = it['amount']
            if not amount or amount <= 0:
                continue
            if not it.get('debit_account') or not it.get('credit_account'):
                self.message_post(body=_(
                    "Ligne « %(l)s » ignorée dans la pièce OD : compte "
                    "manquant dans la configuration des invendus.",
                    l=it.get('label', '')))
                continue
            analytic = it.get('analytic') or False
            lines.append((0, 0, {
                'name': it.get('label') or ref,
                'account_id': it['debit_account'].id,
                'debit': amount, 'credit': 0.0,
                'analytic_distribution': analytic,
            }))
            lines.append((0, 0, {
                'name': it.get('label') or ref,
                'account_id': it['credit_account'].id,
                'debit': 0.0, 'credit': amount,
                'analytic_distribution': analytic,
            }))
        if not lines:
            self.message_post(body=_(
                "Aucune écriture d'invendus générée : valeur nulle. "
                "Vérifiez que les coûts standard des produits sont renseignés."))
            return Move
        move = Move.create({
            'move_type': 'entry',
            'journal_id': journal.id,
            'company_id': company.id,
            'date': date,
            'ref': ref,
            'sopai_atelier_id': atelier.id if atelier else False,
            'line_ids': lines,
        })
        move.action_post()
        return move
