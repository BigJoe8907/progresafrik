/** @odoo-module **/
/**
 * Hide the chatter for users whose access pack sets `hide_chatter`.
 *
 * The flag is injected in `session_info` (see models/ir_http.py).  A CSS
 * rule is the most robust way to cover every chatter placement (aside
 * panel, bottom of the form, attachment-preview side panel) across view
 * layouts.
 *
 * Defensive: if the flag is absent (module loading, older session) we do
 * nothing — fail open, like the rest of the suite.
 */

import { session } from "@web/session";

if (session.nc_hide_chatter) {
    const style = document.createElement("style");
    style.textContent = `
        .o-mail-ChatterContainer,
        .o-mail-Chatter,
        .o-mail-Form-chatter {
            display: none !important;
        }
    `;
    document.head.appendChild(style);
}
