# -*- coding: utf-8 -*-
from odoo import models, api

class AccountMove(models.Model):
    _inherit = 'account.move'

    def _reverse_moves(self, default_values_list=None, cancel=False):
        # Call super to create the reversal moves normally (which usually swaps Debit/Credit)
        reverse_moves = super()._reverse_moves(default_values_list=default_values_list, cancel=cancel)
        
        # Apply Storno logic if enabled on the company
        for move in reverse_moves:
            if move.company_id.account_storno:
                # Iterate over lines to transform positive Reversal values into negative Storno values
                # maintaining the same Balance but swapping Debit/Credit columns visually/logically.
                
                # Note: 'check_move_validity=False' context is used to avoid triggering 
                # unnecessary validations during the transformation related to balanced moves,
                # although mathematically the balance remains consistent for each line modification.
                
                for line in move.line_ids:
                    # Case 1: The line is currently a generic Debit (e.g. standard reversal of a Credit line)
                    # We want it to be a Negative Credit.
                    if line.debit > 0 and line.credit == 0:
                        # Current: Debit=X, Credit=0 => Balance = X
                        # Target: Debit=0, Credit=-X => Balance = 0 - (-X) = X
                        current_debit = line.debit
                        line.with_context(check_move_validity=False).write({
                            'credit': -current_debit,
                            'debit': 0,
                        })
                    
                    # Case 2: The line is currently a generic Credit (e.g. standard reversal of a Debit line)
                    # We want it to be a Negative Debit.
                    elif line.credit > 0 and line.debit == 0:
                        # Current: Debit=0, Credit=X => Balance = -X
                        # Target: Debit=-X, Credit=0 => Balance = -X - 0 = -X
                        current_credit = line.credit
                        line.with_context(check_move_validity=False).write({
                            'debit': -current_credit,
                            'credit': 0,
                        })
                        
        return reverse_moves
