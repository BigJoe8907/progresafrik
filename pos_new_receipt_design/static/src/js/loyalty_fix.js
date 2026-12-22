/** @odoo-module */

import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { patch } from "@web/core/utils/patch";

patch(PosOrder.prototype, {
    // Keep this method to inform Odoo that we WANT more items
    _computeUnclaimedFreeProductQty(reward, coupon_id, product, remainingPoints) {
        let result = super._computeUnclaimedFreeProductQty(...arguments);
        try {
            if (reward.reward_type === 'product' &&
                reward.program_id.program_type === 'promotion') {

                const orderLines = this.getOrderlines();
                let totalQty = 0;

                for (const line of orderLines) {
                    const lineProduct = line.getProduct ? line.getProduct() : line.product;
                    if (lineProduct && lineProduct.id === product.id) {
                        const qty = line.getQuantity ? line.getQuantity() : (line.quantity || 0);
                        totalQty += qty;
                    }
                }

                // DYNAMIC RULE DETECTION
                // We assume there's one main rule determining the threshold.
                // We select the rule with the highest minimum_qty > 1, OR simply the first rule.
                // Generally promotional rules for "Buy X Get Y" have a minimum_qty.
                const rules = reward.program_id.rule_ids || [];
                // Find a rule that looks like a threshold (min_qty > 1)
                const targetRule = rules.find(r => r.minimum_qty > 1);

                if (targetRule) {
                    // Ratio is determined by the rule's minimum_qty configuration in Odoo
                    // Usage: if user sets "Minimum 6", ratio is 6.
                    // If user sets "Minimum 3", ratio is 3.
                    const ratio = targetRule.minimum_qty;

                    if (ratio > 0) {
                        const forcedFreeQty = Math.floor(totalQty / ratio);

                        let claimed = 0;
                        for (const line of orderLines) {
                            if (line.is_reward_line && line.reward_id.id === reward.id) {
                                const qty = line.getQuantity ? line.getQuantity() : (line.quantity || 0);
                                claimed += qty;
                            }
                        }
                        const finalUnclaimed = Math.max(0, forcedFreeQty - claimed);

                        console.log(`[LoyaltyFix V6] Product=${product.display_name} Total=${totalQty} Ratio=${ratio} FreeTarget=${forcedFreeQty} Unclaimed=${finalUnclaimed}`);

                        if (finalUnclaimed > result) {
                            return finalUnclaimed;
                        }
                    }
                }
            }
        } catch (err) {
            console.error("[LoyaltyFix] Error computeUnclaimed:", err);
        }
        return result;
    },

    // Override this to FORCE the creation of reward lines with the correct quantity
    _getRewardLineValuesProduct(args) {
        const results = super._getRewardLineValuesProduct(args);

        try {
            const reward = args["reward"];
            const product = args["product"] || (reward.reward_product_ids && reward.reward_product_ids[0]);

            if (results && results.length > 0 &&
                reward.reward_type === 'product' &&
                reward.program_id.program_type === 'promotion') {

                const orderLines = this.getOrderlines();
                let totalQty = 0;
                for (const line of orderLines) {
                    const lineProduct = line.getProduct ? line.getProduct() : line.product;
                    if (lineProduct && lineProduct.id === product.id) {
                        const qty = line.getQuantity ? line.getQuantity() : (line.quantity || 0);
                        totalQty += qty;
                    }
                }

                // Dynamic Ratio Logic again
                const rules = reward.program_id.rule_ids || [];
                const targetRule = rules.find(r => r.minimum_qty > 1);

                if (targetRule) {
                    const ratio = targetRule.minimum_qty;
                    if (ratio > 0) {
                        const expectedTotalFree = Math.floor(totalQty / ratio);

                        let alreadyClaimed = 0;
                        for (const line of orderLines) {
                            if (line.is_reward_line && line.reward_id.id === reward.id) {
                                const qty = line.getQuantity ? line.getQuantity() : (line.quantity || 0);
                                alreadyClaimed += qty;
                            }
                        }

                        const qtyNeeded = Math.max(0, expectedTotalFree - alreadyClaimed);

                        if (results[0].qty < qtyNeeded) {
                            console.log(`[LoyaltyFix V6] Forcing reward qty. Old: ${results[0].qty}, New: ${qtyNeeded} (Ratio: ${ratio})`);
                            results[0].qty = qtyNeeded;

                            if (results[0].points_cost && results[0].qty > 0) {
                                results[0].points_cost = reward.required_points * qtyNeeded;
                            }
                        }
                    }
                }
            }
        } catch (err) {
            console.error("[LoyaltyFix] Error getRewardLineValues:", err);
        }

        return results;
    }
});
