# -*- coding: utf-8 -*-
"""Password history.

Stores hashed past passwords so the policy can refuse re-use of recent
passwords.  Hash is stored via werkzeug.security (pbkdf2/scrypt depending
on Python build).
"""
import logging
from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class NcPasswordHistory(models.Model):
    _name = 'nc.password.history'
    _description = 'NC Password History'
    _order = 'created_at desc'

    user_id = fields.Many2one(
        'res.users', required=True, ondelete='cascade', index=True,
    )
    password_hash = fields.Char(required=True, readonly=True)
    created_at = fields.Datetime(
        default=fields.Datetime.now, readonly=True, index=True,
    )

    @api.autovacuum
    def _gc_old_entries(self):
        """Keep the table from growing without bound.

        We only need the last N entries per user (N = configured history
        count).  Anything beyond 4x that limit is safe to delete.
        """
        ICP = self.env['ir.config_parameter'].sudo()
        try:
            keep = int(ICP.get_param(
                'nc_odoo_access_managment.pwd_history_count', '0',
            ))
        except (TypeError, ValueError):
            keep = 0
        if keep <= 0:
            return
        keep_per_user = max(keep * 4, 20)
        # naive but safe: group by user
        users = self.read_group(
            [], ['user_id'], ['user_id'],
        )
        for grp in users:
            uid = grp['user_id'][0] if grp.get('user_id') else False
            if not uid:
                continue
            entries = self.search(
                [('user_id', '=', uid)], order='created_at desc',
            )
            if len(entries) > keep_per_user:
                entries[keep_per_user:].unlink()
