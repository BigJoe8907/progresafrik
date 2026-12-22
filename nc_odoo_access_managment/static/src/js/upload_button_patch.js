/** @odoo-module **/
/**
 * Hide the "Upload" button on invoice/bill list views and the journal
 * dashboard for users whose access pack blocks document upload
 * (`hide_upload` on a model rule for account.move).
 *
 * The list is injected in `session_info` (see models/ir_http.py).
 * Cosmetic layer only — the real block is server-side in
 * controllers/dataset.py (create_document_from_attachment is gated).
 */

import { session } from "@web/session";

const blocked = session.nc_upload_blocked_models || [];

if (blocked.includes("account.move")) {
    const style = document.createElement("style");
    style.textContent = `
        .o_button_upload_bill,
        button[name="action_create_from_attachment"] {
            display: none !important;
        }
    `;
    document.head.appendChild(style);
}
