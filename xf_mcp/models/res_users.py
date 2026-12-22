# Copyright 2024 XFanis
# License OPL-1 or later (https://www.odoo.com/documentation/master/legal/licenses.html).

from odoo import fields, models


class ResUsers(models.Model):
    _inherit = "res.users"

    mcp_is_readonly = fields.Boolean(
        string="MCP Read-Only Mode",
        default=False,
        help="When enabled, this user can only call read-only MCP tools "
        "(search, read, count, read_group, etc.). "
        "Write tools (create, write, unlink, method_call) are blocked. "
        "Superseded by the global read-only setting.",
    )

    @property
    def SELF_READABLE_FIELDS(self):  # pylint: disable=invalid-name  # noqa: N802
        return super().SELF_READABLE_FIELDS + ["mcp_is_readonly"]

    @property
    def SELF_WRITEABLE_FIELDS(self):  # pylint: disable=invalid-name  # noqa: N802
        return super().SELF_WRITEABLE_FIELDS + ["mcp_is_readonly"]
