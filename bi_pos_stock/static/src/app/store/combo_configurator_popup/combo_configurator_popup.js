/** @odoo-module */

import { ComboConfiguratorPopup } from "@point_of_sale/app/components/popups/combo_configurator_popup/combo_configurator_popup";
import { patch } from "@web/core/utils/patch";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";

function parseQuantTextSafe(qtext) {
    try {
        return qtext ? JSON.parse(qtext) : {};
    } catch {
        return {};
    }
}

function getUsedQtyInOrder(pos, product) {
    const order = pos.getOrder();
    if (!order) return 0;

    let qty = 0;
    for (const line of order.getOrderlines()) {
        const p = line.product || line.product_id;
        if (!p) continue;
        if (p.id === product.id) {
            qty += line.qty || 0;
        }
    }
    return qty;
}

patch(ComboConfiguratorPopup.prototype, {
    _getAvailableStock(product) {
        const pos = this.pos;
        const config = pos.config;

        if (!product || product.type === "service") {
            return Infinity;
        }

        const stockType = config.pos_stock_type;
        const showSpecific = config.show_stock_location === "specific";
        const quants = parseQuantTextSafe(product.quant_text);

        let activeLocationIds = [];
        if (showSpecific) {
            const loc = pos.custom_stock_locations?.[0];
            if (loc?.id) {
                activeLocationIds = [loc.id];
            } else if (config.stock_location_id?.id) {
                activeLocationIds = [config.stock_location_id.id];
            }
        }

        let available = 0;

        if (Object.keys(quants).length) {
            if (activeLocationIds.length) {
                for (const locId of activeLocationIds) {
                    const row = quants[locId];
                    if (!row) continue;
                    available += stockType === "onhand"
                        ? row[0] ?? 0
                        : row[3] ?? 0;
                }
            } else {
                for (const k in quants) {
                    const row = quants[k];
                    available += stockType === "onhand"
                        ? row[0] ?? 0
                        : row[3] ?? 0;
                }
            }
        } else {
            available += stockType === "onhand"
                ? product.qty_available ?? 0
                : product.virtual_available ?? 0;
        }

        const usedQty = getUsedQtyInOrder(pos, product);

        return available - usedQty;
    },


    confirm() {
        const selected = this.getSelectedComboItems();
        for (const item of selected.flat()) {
            const product = item.combo_item_id.product_id;
            const available = this._getAvailableStock(product);
            if (!this.pos.config.pos_allow_order && available <= 0) {
                this.env.services.dialog.add(AlertDialog, {
                    title: _t("Out of Stock"),
                    body: _t(`${product.display_name} is out of stock.`),
                });
                return;
            }
        }

        this.props.getPayload(selected);
        this.props.close();
    },
});
