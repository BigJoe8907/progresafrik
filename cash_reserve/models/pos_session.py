# -*- coding: utf-8 -*-
"""Pont Point de vente → Réserve de monnaie.

Lorsqu'une caissière effectue une sortie de caisse de type « Fond de caisse »
et indique les petites coupures souhaitées en échange, le POS appelle cette
méthode : elle crée et ÉMET automatiquement le bon de réapprovisionnement du
fonds de caisse rattaché au point de vente (procédure CAI-002).
"""
from odoo import _, api, models


class PosSession(models.Model):
    _inherit = 'pos.session'

    def sopai_create_fund_bon(self, remises, demandees):
        """``remises`` / ``demandees`` : dictionnaires {coupure: quantité}.

        Renvoie un dict décrivant le bon créé, ou False si le point de vente
        n'est rattaché à aucun fonds de caisse.
        """
        self.ensure_one()
        fund = self.env['cash.fund'].sudo()._get_for_pos_config(
            self.config_id.id)
        if not fund:
            return False
        remises = {int(k): v for k, v in (remises or {}).items() if v}
        demandees = {int(k): v for k, v in (demandees or {}).items() if v}
        bon = fund.sudo()._create_bon_from_pos(
            remises, demandees, cashier_id=self.env.uid)
        if not bon:
            return False
        return {
            'name': bon.name,
            'fund': fund.name,
            'amount_remis': bon.amount_remis,
            'amount_demande': bon.amount_demande,
        }

    @api.model
    def sopai_fund_opening_billetage(self, config_id):
        """Composition du fonds de caisse constitué pour un point de vente,
        destinée à pré-remplir le billetage à l'OUVERTURE de la session.

        Dès que le fonds est CONSTITUÉ, sa composition est disponible au
        point de vente : dernier comptage d'ouverture s'il existe (sinon la
        composition de référence), corrigé par les bons de
        réapprovisionnement exécutés depuis.

        Ce n'est qu'une PROPOSITION : la caissière corrige la grille selon
        ce qu'elle a réellement en main, et sa saisie est enregistrée comme
        nouveau comptage (``sopai_record_fund_count``).

        Renvoie {'fund': nom, 'total': montant, 'lines': [{'denom', 'qty',
        'amount'}]} ou False si aucun fonds constitué n'est rattaché à ce
        point de vente.
        """
        fund = self.env['cash.fund'].sudo()._get_for_pos_config(config_id)
        if not fund or not fund.is_constituted:
            return False
        theo = fund._theoretical_qty_by_denom()
        lines = [{'denom': d, 'qty': q, 'amount': d * q}
                 for d, q in sorted(theo.items(), reverse=True) if q]
        return {
            'fund': fund.name,
            'total': sum(l['amount'] for l in lines),
            'lines': lines,
        }

    @api.model
    def sopai_record_fund_count(self, config_id, billetage, session_id=None):
        """Enregistre le billetage d'ouverture comme comptage du fonds.

        Ce que la caissière déclare avoir en main fait foi : ce comptage
        devient le point de départ de la composition du fonds. Sans lui, la
        correction qu'elle apporte chaque matin serait perdue et l'ouverture
        du lendemain réafficherait la même composition théorique.

        ``billetage`` : {coupure: quantité}. Renvoie le nom du comptage créé,
        ou False si aucun fonds n'est rattaché au point de vente.
        """
        fund = self.env['cash.fund'].sudo()._get_for_pos_config(config_id)
        if not fund:
            return False
        session = self.browse(session_id).exists() if session_id else None
        counts = {int(k): v for k, v in (billetage or {}).items() if v}
        count = self.env['cash.fund.count'].sudo().record_from_pos(
            fund, counts, session=session)
        return {'name': count.display_name, 'difference': count.difference} \
            if count else False

    def sopai_fund_for_config(self):
        """Fonds de caisse rattaché au point de vente de cette session."""
        self.ensure_one()
        fund = self.env['cash.fund'].sudo()._get_for_pos_config(
            self.config_id.id)
        return {'id': fund.id, 'name': fund.name} if fund else False
