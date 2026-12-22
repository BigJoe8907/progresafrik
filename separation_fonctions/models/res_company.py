# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import _, fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    sf_enabled = fields.Boolean(
        string="Appliquer la séparation des fonctions", default=False,
        help="Si coché, les contrôles de séparation des fonctions "
             "s'appliquent pour CETTE société : rôles (Acheteur / "
             "Réceptionnaire / Comptable / Caissier), workflow de "
             "soumission/validation des paiements fournisseurs et plafonds "
             "espèces. Si décoché, aucun contrôle n'est appliqué.")
    sf_payment_validator1_id = fields.Many2one(
        'res.users', string="Validateur paiement 1",
        help="Premier validateur des demandes de paiement fournisseur "
             "(workflow « Soumettre pour paiement »).")
    sf_payment_validator2_id = fields.Many2one(
        'res.users', string="Validateur paiement 2",
        help="Second validateur des demandes de paiement fournisseur. Le "
             "paiement n'est possible qu'après ses DEUX validations.")
    sf_cash_daily_limit = fields.Float(
        string="Plafond espèces / jour", default=100000.0,
        help="Montant maximal des paiements fournisseurs EN ESPÈCES par "
             "jour (tous paiements confondus). 0 = pas de plafond.")
    sf_cash_weekly_limit = fields.Float(
        string="Plafond espèces / semaine", default=250000.0,
        help="Montant maximal des paiements fournisseurs EN ESPÈCES par "
             "semaine (lundi à dimanche). 0 = pas de plafond.")

    def sf_cash_violation_message(self, journal, amount, pdate,
                                  exclude_payment_id=None):
        """Renvoie le message de dépassement (journalier ou hebdomadaire) si
        un paiement fournisseur EN ESPÈCES de ``amount`` sur ``journal`` à la
        date ``pdate`` dépasserait un plafond, sinon False. Partagé entre le
        paiement et l'assistant « Payer »."""
        self.ensure_one()
        if not self.sf_enabled:
            return False
        if not journal or journal.type != 'cash':
            return False
        daily = self.sf_cash_daily_limit or 0.0
        weekly = self.sf_cash_weekly_limit or 0.0
        if daily <= 0 and weekly <= 0:
            return False
        pdate = pdate or fields.Date.context_today(self)
        Payment = self.env['account.payment'].sudo()
        base_domain = [
            ('company_id', '=', self.id),
            ('payment_type', '=', 'outbound'),
            ('partner_type', '=', 'supplier'),
            ('journal_id.type', '=', 'cash'),
            ('state', 'not in',
             ('draft', 'canceled', 'cancelled', 'rejected')),
        ]
        if exclude_payment_id:
            base_domain.append(('id', '!=', exclude_payment_id))

        def fmt(v):
            return '{:,.0f}'.format(v).replace(',', ' ')

        if daily > 0:
            done = sum(Payment.search(
                base_domain + [('date', '=', pdate)]).mapped('amount'))
            if done + amount > daily + 0.001:
                return _(
                    "⛔ Plafond espèces JOURNALIER dépassé\n\n"
                    "Plafond / jour : %(lim)s\n"
                    "Déjà payé en espèces ce jour : %(done)s\n"
                    "Ce paiement : %(amt)s\n"
                    "Total : %(tot)s",
                    lim=fmt(daily), done=fmt(done), amt=fmt(amount),
                    tot=fmt(done + amount))
        if weekly > 0:
            week_start = pdate - timedelta(days=pdate.weekday())
            week_end = week_start + timedelta(days=6)
            done = sum(Payment.search(
                base_domain + [('date', '>=', week_start),
                               ('date', '<=', week_end)]).mapped('amount'))
            if done + amount > weekly + 0.001:
                return _(
                    "⛔ Plafond espèces HEBDOMADAIRE dépassé\n\n"
                    "Plafond / semaine : %(lim)s\n"
                    "Déjà payé en espèces cette semaine (du %(d1)s au "
                    "%(d2)s) : %(done)s\n"
                    "Ce paiement : %(amt)s\n"
                    "Total : %(tot)s",
                    lim=fmt(weekly), done=fmt(done), amt=fmt(amount),
                    tot=fmt(done + amount),
                    d1=week_start.strftime('%d/%m/%Y'),
                    d2=week_end.strftime('%d/%m/%Y'))
        return False
