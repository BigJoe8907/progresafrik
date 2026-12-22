# -*- coding: utf-8 -*-
import re

from odoo import _, models

# Capture les lignes de billetage du type "3 x 1 000 CFA" (séparateurs de
# milliers en espaces insécables possibles).
_BILLETAGE_RE = re.compile(r'(\d+)\s*[xX]\s*([\d\s  .,]+?)\s*CFA')


class PosSession(models.Model):
    _inherit = 'pos.session'

    def _prepare_account_bank_statement_line_vals(self, session, sign, amount,
                                                  reason, partner_id, extras):
        """Sortie de FOND DE CAISSE : contrepartie sur le compte de virement.

        Par défaut, toute sortie de caisse est comptabilisée face au compte
        d'attente du journal (« Bank Suspense Account ») : la ligne reste
        donc « à rapprocher ». C'est le comportement voulu pour la sortie de
        RECETTE, qui doit être rapprochée du versement.

        La sortie de FOND DE CAISSE est au contraire le premier maillon
        d'une chaîne de virements internes (procédure CAI-002) : la caisse
        recette est créditée par le compte de virement configuré sur la
        réserve de monnaie, que le bon de réapprovisionnement vient ensuite
        solder en débitant le compte du fonds (57120x). Quand la réserve
        demande à solder la sortie d'office, cette contrepartie est forcée
        dès la création : la ligne naît soldée et ne remonte plus dans le
        rapprochement. Sinon elle reste sur le compte d'attente, à traiter
        par un modèle de rapprochement automatique.

        Sans module Réserve de monnaie ou sans compte de virement
        configuré, le comportement d'origine est conservé.
        """
        vals = super()._prepare_account_bank_statement_line_vals(
            session, sign, amount, reason, partner_id, extras)
        if (extras or {}).get('sopaiOperation') != 'fond':
            return vals
        if 'cash.fund' not in self.env:
            return vals
        reserve = self.env['cash.fund'].sudo()._get_for_pos_config(
            session.config_id.id).reserve_id
        if reserve.pos_transfer_account_id and reserve.pos_transfer_auto_settle:
            vals['counterpart_account_id'] = reserve.pos_transfer_account_id.id
        return vals

    def _sopai_parse_billetage(self, notes):
        """Transforme les notes de billetage (texte) en {coupure: nombre}."""
        result = {}
        for match in _BILLETAGE_RE.finditer(notes or ''):
            count = int(match.group(1))
            denom = int(re.sub(r'[^\d]', '', match.group(2)) or 0)
            if denom:
                result[denom] = result.get(denom, 0) + count
        return result

    def _sopai_billetage_table(self):
        """Tableau du billetage : par coupure, le nombre et le montant à
        l'ouverture et à la clôture."""
        self.ensure_one()
        opening = self._sopai_parse_billetage(self.opening_notes)
        closing = self._sopai_parse_billetage(self.closing_notes)
        rows = []
        for denom in sorted(set(opening) | set(closing), reverse=True):
            oc = opening.get(denom, 0)
            cc = closing.get(denom, 0)
            rows.append({
                'denom': denom,
                'open_count': oc, 'open_amount': denom * oc,
                'close_count': cc, 'close_amount': denom * cc,
            })
        return rows

    def _sopai_brouillard_lines(self):
        """Mouvements de caisse de la session avec solde cumulé : ventes en
        espèces, puis entrées, puis sorties. Les ventes en espèces sont
        calculées (solde théorique - ouverture - entrées + sorties) pour
        apparaître même avant la clôture (où la ligne agrégée n'existe pas
        encore)."""
        self.ensure_one()
        in_lines, out_lines = [], []
        total_in, total_out = 0.0, 0.0
        for st in self.statement_line_ids.sorted(lambda l: (l.date or '', l.id)):
            ref = st.payment_ref or ''
            if '-out-' in ref:
                out_lines.append((st, ref.split('-out-', 1)[1] or '—'))
                total_out += -st.amount
            elif '-in-' in ref:
                in_lines.append((st, ref.split('-in-', 1)[1] or '—'))
                total_in += st.amount
            # La ligne agrégée des ventes (créée à la clôture) est ignorée :
            # on recalcule les ventes espèces ci-dessous.
        sales = (self.cash_register_balance_end or 0.0) \
            - (self.cash_register_balance_start or 0.0) - total_in + total_out

        lines = []
        balance = self.cash_register_balance_start or 0.0
        balance += sales
        lines.append({
            'date': self.start_at,
            'label': _("Ventes en espèces"),
            'amount_in': sales if sales >= 0 else 0.0,
            'amount_out': -sales if sales < 0 else 0.0,
            'balance': balance,
        })
        for st, reason in in_lines:
            balance += st.amount
            lines.append({
                'date': st.date, 'label': _("Entrée : %s", reason),
                'amount_in': st.amount, 'amount_out': 0.0, 'balance': balance,
            })
        for st, reason in out_lines:
            balance += st.amount
            lines.append({
                'date': st.date, 'label': _("Sortie : %s", reason),
                'amount_in': 0.0, 'amount_out': -st.amount, 'balance': balance,
            })
        return lines

    def _sopai_cash_moves(self, direction):
        """Mouvements de caisse manuels : direction 'in' (entrées) ou 'out'
        (sorties). Renvoie date, motif et montant (positif)."""
        self.ensure_one()
        token = '-out-' if direction == 'out' else '-in-'
        moves = []
        for st in self.statement_line_ids.sorted(lambda l: (l.date or '', l.id)):
            ref = st.payment_ref or ''
            if token in ref:
                moves.append({
                    'date': st.date,
                    'reason': ref.split(token, 1)[1] or '—',
                    'amount': abs(st.amount),
                })
        return moves

    def sopai_cashout_amounts(self):
        """Montants automatiques pour le décaissement de fin de journée :

        * ``recette`` = total des ventes réglées en ESPÈCES (mode « Espèces »
          uniquement) de la session ;
        * ``fond`` = fond de caisse d'ouverture (billetage saisi à
          l'ouverture).

        Le caissier décaisse d'abord la recette, puis le fond de caisse ;
        chaque sortie exige un billetage dont le total doit égaler le montant.

        Les ACOMPTES de commande encaissés en espèces (module pos_acompte) font
        partie de la recette : l'argent est dans le tiroir et doit être
        décaissé avec le reste.

        NB : chez SOPAI, les modes Mobile Money / MOOV sont rangés dans des
        journaux de type caisse (donc ``is_cash_count = True``). On ne peut
        donc PAS se fier à ``is_cash_count`` seul : on cible explicitement le
        mode de paiement en espèces par son nom (« Espèces »).
        """
        self.ensure_one()
        cash_methods = self.env['pos.payment.method'].search([
            ('is_cash_count', '=', True),
            ('name', 'ilike', 'esp'),
        ])
        payments = self.env['pos.payment'].search([
            ('session_id', '=', self.id),
            ('payment_method_id', 'in', cash_methods.ids),
        ])
        recette = sum(payments.mapped('amount')) \
            + self._sopai_acomptes_cash(cash_methods)
        return {
            'recette': recette,
            'fond': self.cash_register_balance_start or 0.0,
        }

    def _sopai_acomptes_cash(self, cash_methods):
        """Acomptes de commande encaissés en espèces pendant la session, moins
        les remboursements d'acomptes qui y ont été faits.

        Le montant est lu sur les mouvements de caisse des acomptes (signés :
        entrée positive, remboursement négatif), donc il colle exactement à ce
        qui est physiquement dans le tiroir. Dépendance douce : renvoie 0 si le
        module des acomptes n'est pas installé."""
        self.ensure_one()
        if 'pos.acompte' not in self.env:
            return 0.0
        Acompte = self.env['pos.acompte'].sudo()
        deposits = Acompte.search([
            ('session_id', '=', self.id),
            ('payment_method_id', 'in', cash_methods.ids)])
        refunds = Acompte.search([
            ('refund_session_id', '=', self.id),
            ('payment_method_id', 'in', cash_methods.ids)])
        return sum(deposits.mapped('statement_line_id.amount')) \
            + sum(refunds.mapped('refund_statement_line_id.amount'))

    def _sopai_payment_recap(self):
        """Récapitulatif des ventes par mode de paiement (espèces, mobile
        money, carte, etc.) pour la session."""
        self.ensure_one()
        groups = self.env['pos.payment']._read_group(
            [('session_id', '=', self.id)],
            ['payment_method_id'], ['amount:sum'])
        return [{'method': method.display_name, 'amount': amount}
                for method, amount in groups if method]
