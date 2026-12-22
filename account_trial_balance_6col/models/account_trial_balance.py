# -*- coding: utf-8 -*-
from odoo import api, models


class AccountTrialBalanceReportHandler6Col(models.AbstractModel):
    _name = 'account.trial.balance.report.handler.6col'
    _inherit = 'account.trial.balance.report.handler'
    _description = 'Trial Balance Custom Handler 6 Columns'

    @api.model
    def _display_single_column_for_initial_and_end_sections(self, options):
        # Toujours afficher Débit et Crédit pour le Solde Initial et le Solde Final
        # (au lieu d'une seule colonne "Solde")
        return False

    # ------------------------------------------------------------------
    # Helpers d'identification des lignes
    # ------------------------------------------------------------------
    def _6col_is_total_line(self, report, line):
        """True si la ligne est la ligne de TOTAL général du rapport.

        On accepte deux cas :
          - markup 'total' (ligne de total standard Odoo) ;
          - ligne d'agrégation racine (modèle account.report.line), qui
            porte le cumul de tous les comptes quand le rapport est plié.
        """
        line_id = line.get('id')
        if not line_id:
            return False
        try:
            if report._get_markup(line_id) == 'total':
                return True
        except Exception:
            pass
        try:
            model, dummy = report._get_model_info_from_id(line_id)
            if model == 'account.report.line':
                return True
        except Exception:
            pass
        return False

    def _6col_is_account_leaf(self, report, line):
        """True si la ligne correspond à un compte (feuille account.account).

        Sert à n'accumuler le total QUE sur les comptes, sans double compte
        avec les lignes de groupe (account.group) en mode hiérarchie.
        """
        line_id = line.get('id')
        if not line_id:
            return False
        try:
            model, dummy = report._get_model_info_from_id(line_id)
            return model == 'account.account'
        except Exception:
            return False

    @staticmethod
    def _6col_blocks(line, options):
        """Regroupe les colonnes d'une ligne par (block_id, col_type) en
        repérant la colonne 'debit' et la colonne 'credit' de chaque bloc."""
        columns_by_block = {}
        for col in line['columns']:
            group_key = col['column_group_key']
            forced = options['column_groups'][group_key]['forced_options']
            col_type = forced.get('trial_balance_column_type')
            block_id = forced.get('trial_balance_column_block_id')

            key = (block_id, col_type)
            if key not in columns_by_block:
                columns_by_block[key] = {'debit': None, 'credit': None}

            if col['expression_label'] == 'debit':
                columns_by_block[key]['debit'] = col
            elif col['expression_label'] == 'credit':
                columns_by_block[key]['credit'] = col
        return columns_by_block

    def _6col_write(self, report, options, col, val):
        """Écrit une valeur dans une colonne avec le formatage adéquat."""
        col['no_format'] = val
        col['is_zero'] = self.env.company.currency_id.is_zero(val)
        if not col['is_zero']:
            col['name'] = report._format_value(
                options, val, figure_type=col.get('figure_type'))
        else:
            col['name'] = ''

    def _custom_line_postprocessor(self, report, options, lines):
        # On appelle le traitement standard d'Odoo
        lines = super()._custom_line_postprocessor(report, options, lines)

        # Accumulateurs du total général, par bloc (Initial / Final) :
        # somme des débits nettés et somme des crédits nettés des comptes.
        totals = {}                # {(block_id, col_type): {'debit':.., 'credit':..}}
        total_lines = []           # lignes de total à remplir en 2e passe

        # --- Passe 1 : netter chaque ligne et cumuler les totaux ----------
        for line in lines:
            columns_by_block = self._6col_blocks(line, options)
            is_total = self._6col_is_total_line(report, line)
            is_leaf = self._6col_is_account_leaf(report, line)

            if is_total:
                # On traite la ligne de total en 2e passe (une fois le cumul
                # complet), pour afficher la SOMME et non le net.
                total_lines.append(columns_by_block)
                continue

            for (block_id, col_type), cols in columns_by_block.items():
                if col_type not in ('initial_balance', 'end_balance'):
                    continue
                if not (cols['debit'] and cols['credit']):
                    continue

                debit_val = cols['debit'].get('no_format', 0.0)
                credit_val = cols['credit'].get('no_format', 0.0)

                # On nettoie le solde pour n'avoir qu'une seule colonne remplie
                balance = debit_val - credit_val
                if balance >= 0:
                    new_debit, new_credit = balance, 0.0
                else:
                    new_debit, new_credit = 0.0, -balance

                self._6col_write(report, options, cols['debit'], new_debit)
                self._6col_write(report, options, cols['credit'], new_credit)

                # Cumul du total général : uniquement sur les comptes
                # (évite le double comptage avec les lignes de groupe).
                if is_leaf:
                    acc = totals.setdefault(
                        (block_id, col_type), {'debit': 0.0, 'credit': 0.0})
                    acc['debit'] += new_debit
                    acc['credit'] += new_credit

        # --- Passe 2 : renseigner la SOMME débit / crédit sur le total ----
        for columns_by_block in total_lines:
            for (block_id, col_type), cols in columns_by_block.items():
                if col_type not in ('initial_balance', 'end_balance'):
                    continue
                if not (cols['debit'] and cols['credit']):
                    continue
                acc = totals.get((block_id, col_type),
                                 {'debit': 0.0, 'credit': 0.0})
                self._6col_write(report, options, cols['debit'], acc['debit'])
                self._6col_write(report, options, cols['credit'], acc['credit'])

        return lines
