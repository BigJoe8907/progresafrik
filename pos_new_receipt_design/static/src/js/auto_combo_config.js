/** @odoo-module **/

import { PosStore } from "@point_of_sale/app/services/pos_store";
import { PosOrderline } from "@point_of_sale/app/models/pos_order_line";
import { patch } from "@web/core/utils/patch";

patch(PosStore.prototype, {
    /**
     * Override handleComboProduct to automatically select all items in the combo
     * without showing the popup, and populate the payload.
     */
    async handleComboProduct(values, order, configure = true, { line } = {}) {
        if (values.product_tmpl_id.isCombo() && configure) {
            const productTemplate = values.product_tmpl_id;
            const itemsIncluded = [];
            const itemsExtra = [];

            // Automatically select 1 of each item available in the combo options
            for (const combo of productTemplate.combo_ids) {
                if (combo.combo_item_ids && combo.combo_item_ids.length > 0) {
                    for (const comboItem of combo.combo_item_ids) {
                        itemsIncluded.push({
                            combo_item_id: comboItem,
                            qty: 1,
                            configuration: {},
                        });
                    }
                }
            }

            values.payload = [itemsIncluded, itemsExtra];
            return super.handleComboProduct(values, order, configure, { line });
        }

        return super.handleComboProduct(...arguments);
    }
});

patch(PosOrderline.prototype, {
    /**
     * Propagate quantity changes from Parent Combo Line to Child Combo Lines.
     */
    setQuantity(quantity, keep_price) {
        const result = super.setQuantity(...arguments);

        // Synchronize Parent Quantity -> Child Quantities
        if (result && this.combo_line_ids && this.combo_line_ids.length > 0) {
            const newParentQty = this.getQuantity();
            for (const child of this.combo_line_ids) {
                if (child.getQuantity() !== newParentQty) {
                    child.setQuantity(newParentQty, keep_price);
                }
            }
        }
        return result;
    },

    /**
     * Allow merging of Combo Parents.
     */
    canBeMergedWith(orderline) {
        // Standard check
        if (super.canBeMergedWith(orderline)) return true;

        // Custom Logic: Allow merging if BOTH are Combo Parents and identical
        const isThisParent = this.combo_line_ids?.length > 0 && !this.combo_parent_id;
        const isThatParent = orderline.combo_line_ids?.length > 0 && !orderline.combo_parent_id;

        if (isThisParent && isThatParent) {
            if (this.product_id.id !== orderline.product_id.id) return false;
            if (this.getNote() !== orderline.getNote()) return false;
            if (this.getCustomerNote() !== orderline.getCustomerNote()) return false;
            if (this.getDiscount() !== orderline.getDiscount()) return false;

            const ProductPrice = this.models["decimal.precision"].find((dp) => dp.name === "Product Price");
            const price1 = ProductPrice.round(this.price_unit || 0);
            const price2 = ProductPrice.round(orderline.price_unit || 0);

            if (Math.abs(price1 - price2) > 0.01) return false;

            return true;
        }

        return false;
    },

    /**
     * Clean up child lines when a Combo Parent is merged (and thus deleted).
     */
    merge(orderline) {
        super.merge(orderline);

        // IMPORTANT: When standard POS merges a line, it only deletes the 'orderline' (Parent).
        // Since we are forcing a merge of Combos, we MUST manually delete the Children 
        // of the merged-in line to avoid them becoming orphans.
        if (orderline.combo_line_ids && orderline.combo_line_ids.length > 0) {
            const relatedLines = orderline.getAllLinesInCombo();

            relatedLines.forEach(line => {
                // Delete children only. The parent 'orderline' is deleted by the caller (pos_store).
                if (line.uuid !== orderline.uuid) {
                    line.delete();
                }
            });
        }
    }
});
