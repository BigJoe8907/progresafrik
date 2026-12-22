/** @odoo-module **/

import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { patch } from "@web/core/utils/patch";

/**
 * Patch du modèle PosOrder pour inclure les champs de normalisation
 * lors de l'export des données vers le ticket de caisse (OrderReceipt).
 */
patch(PosOrder.prototype, {
    export_for_printing() {
        const result = super.export_for_printing(...arguments);

        // Champs de normalisation ajoutés au ticket POS
        result.secu_codemecefdgi = this.secu_codemecefdgi || "N/A";
        result.secu_nim = this.secu_nim || "N/A";
        result.normalization_date = this.normalization_date || "N/A";
        result.secu_counters = this.secu_counters || "N/A";
        result.secu_datetime = this.secu_datetime || "N/A";
        result.secu_qrcode = this.secu_qrcode || "N/A";
        result.is_normalized = Boolean(this.is_normalized);
        result.qr_code_image = this.qr_code_image || "";

        return result;
    },
});
