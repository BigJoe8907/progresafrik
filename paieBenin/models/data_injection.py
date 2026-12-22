# -*- coding: utf-8 -*-
"""Types de congés livrés avec le module.

Ce fichier portait aussi une fonction `_generate_benin_data` de 130 lignes
qui n'était appelée nulle part. Elle désactivait trois règles multi-société
de `hr_payroll` avant de les remettre — une exception entre les deux les
laissait désactivées — et réécrivait le nom des catégories de règles
standard, pour tous les pays présents dans la base. Elle a été supprimée.
"""
from odoo import api, SUPERUSER_ID
import logging

_logger = logging.getLogger(__name__)

def _generate_benin_leaves(env):
    """ Crée les types de congés natifs (Time Off) de façon défensive.
        - Congé Payé (Bénin) avec accumulation de 2 jours / mois (paie béninoise).
        - Congé sans solde (Bénin) rattaché au work entry BJ_ABS pour la déduction au prorata.
        Toute incompatibilité de champ est ignorée (log) afin de ne jamais bloquer l'installation. """
    try:
        if 'hr.leave.type' not in env:
            _logger.info("hr_holidays absent : génération des congés ignorée.")
            return
        LeaveType = env['hr.leave.type'].sudo().with_context(active_test=False)
        wet = env.ref('paieBenin.worked_days_type_bj_abs', raise_if_not_found=False)

        def upsert(model, domain, vals, create_only=None):
            """ create_only : champs écrits uniquement à la création (ex. request_unit,
                non modifiable si le type a déjà des congés → éviterait une erreur au flush). """
            rec = model.search(domain, limit=1)
            clean = {k: v for k, v in vals.items() if k in model._fields}
            if rec:
                write_vals = {k: v for k, v in clean.items() if k not in (create_only or [])}
                rec.write(write_vals)
            else:
                rec = model.create(clean)
            return rec

        # 1. Congé sans solde -> impacte la paie au prorata via BJ_ABS (décompte en JOURS)
        unpaid_vals = {
            'name': 'Congé sans solde',
            'requires_allocation': 'no',
            'unpaid': True,
            'time_type': 'leave',
            'request_unit': 'day',
        }
        if wet:
            unpaid_vals['work_entry_type_id'] = wet.id
        # request_unit uniquement à la création : on ne touche jamais un type ayant déjà des congés.
        upsert(LeaveType, [('name', '=', 'Congé sans solde')], unpaid_vals, create_only=['request_unit'])

        # 2. Congé payé — on réutilise celui d'Odoo plutôt que d'en créer un
        #    second. Deux types « congés payés » dans la même liste, c'est la
        #    garantie qu'un solde sera saisi sur l'un et lu sur l'autre.
        paid = LeaveType.search([('requires_allocation', '=', 'yes'),
                                 ('time_type', '=', 'leave')], limit=1)
        if not paid:
            paid = upsert(LeaveType, [('name', '=', 'Congé Payé')], {
                'name': 'Congé Payé',
                'requires_allocation': 'yes',
                'time_type': 'leave',
            })

        # 3. Plan d'accumulation 2 jours / mois
        if 'hr.leave.accrual.plan' in env and 'hr.leave.accrual.level' in env:
            Plan = env['hr.leave.accrual.plan'].sudo()
            Level = env['hr.leave.accrual.level'].sudo()
            plan_vals = {'name': 'Accumulation Congés (2 j/mois)'}
            if 'time_off_type_id' in Plan._fields:
                plan_vals['time_off_type_id'] = paid.id
            plan = upsert(Plan, [('name', '=', 'Accumulation Congés (2 j/mois)')], plan_vals)
            if not plan.level_ids:
                level_vals = {
                    'accrual_plan_id': plan.id,
                    'added_value': 2,
                    'added_value_type': 'day',
                    'frequency': 'monthly',
                    'start_count': 0,
                    'start_type': 'day',
                }
                Level.create({k: v for k, v in level_vals.items() if k in Level._fields})

        _logger.info("✓ Congés Bénin (payé 2j/mois + sans solde) configurés.")
    except Exception as e:
        _logger.warning(f"⚠️ Congés Bénin non configurés automatiquement : {e}")
