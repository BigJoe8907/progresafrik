/** @odoo-module */

import { PosStore } from "@point_of_sale/app/services/pos_store";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";

patch(PosStore.prototype, {
    async activateCode(code) {
        console.log("[PosStorePatch] Scanned Code:", code);

        // Attempt normal activation first
        const result = await super.activateCode(code);

        // Log result
        console.log("[PosStorePatch] Activation Result:", result);

        // If it failed (returned string error or false), let's try to debug why
        if (typeof result === 'string' || result === false) {
            console.warn("[PosStorePatch] Activation failed for code:", code);
        }

        return result;
    }
});
