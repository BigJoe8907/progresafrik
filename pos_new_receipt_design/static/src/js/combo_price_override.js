/** @odoo-module **/

import { PosOrderline } from "@point_of_sale/app/models/pos_order_line";
import { patch } from "@web/core/utils/patch";

patch(PosOrderline.prototype, {
    /**
     * Override this method which is the SOURCE of TRUTH for all tax and total calculations.
     * We force the price unit here to ensure totals are correct.
     */
    prepareBaseLineForTaxesComputationExtraValues(customValues = {}) {
        const values = super.prepareBaseLineForTaxesComputationExtraValues(...arguments);

        // LOGIC: If Parent has valid list price -> Parent pays list price, Children are free.

        // 1. Is this a Child Line? AND Parent has a fixed list price?
        if (this.combo_parent_id?.product_id?.lst_price > 0) {
            values.price_unit = 0;
            // Also ensure total_excluded/included are recalculated if needed, 
            // but usually setting price_unit in 'values' is enough for accountTaxHelpers to do the rest.
        }

        // 2. Is this a Parent Line (Combo)? AND Has a fixed list price?
        else if (this.combo_line_ids?.length > 0 && this.product_id?.lst_price > 0) {
            values.price_unit = this.product_id.lst_price;
        }

        return values;
    },

    /**
     * Update setUnitPrice to reflect the same logic in the UI state (price_unit property).
     * This helps when other parts of the code read `line.price_unit` directly.
     */
    setUnitPrice(price) {
        if (this.combo_parent_id?.product_id?.lst_price > 0) {
            super.setUnitPrice(0);
            return;
        }
        if (this.combo_line_ids?.length > 0 && this.product_id?.lst_price > 0) {
            // Force Parent Price to be lst_price
            super.setUnitPrice(this.product_id.lst_price);
            return;
        }
        super.setUnitPrice(price);
    },

    /**
     * Visual override explicitly for the "Display Price" getter.
     * This ensures the UI shows the fixed prices even if something else tries to recompute it differently.
     */
    get displayPrice() {
        if (this.combo_line_ids?.length > 0 && this.product_id?.lst_price > 0) {
            return this.config.iface_tax_included === "total"
                ? this.priceIncl
                : this.priceExcl;
        }
        return super.displayPrice;
    }
});
