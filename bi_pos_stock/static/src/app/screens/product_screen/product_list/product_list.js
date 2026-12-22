/** @odoo-module **/

import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { patch } from "@web/core/utils/patch";
import { useState, useEffect } from "@odoo/owl";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { _t } from "@web/core/l10n/translation";
import { getOnNotified } from "@point_of_sale/utils";

function sumOrderQtyByTemplate(order) {
    const map = {};
    const lines = order?.lines || [];
    for (const ol of lines) {
        const tmplId = ol.product_id.raw.product_tmpl_id;
        map[tmplId] = (map[tmplId] || 0) + (ol.qty || 0);
    }
    return map;
}

function parseQuantTextSafe(qtext) {
    try {
        return qtext ? JSON.parse(qtext) : {};
    } catch {
        return {};
    }
}

patch(PosStore.prototype, {
    async getLowStockProducts() {
        let self = this;
        let low_stock = self.config.low_stock;
        const data = await self.env.services.orm.call(
            "product.product",
            "get_low_stock_products",
            [0, low_stock],
        );
        self.low_stock_products = [];
        for (var k = 0; k < data.length; k++) {
            let product = self.models['product.product'].getBy('id', data[k]);
            if (product) {
                self.low_stock_products.push(product);
            }
        }
    },

    async pay() {
        const self = this;
        const order = this.getOrder();
        const lines = order.getOrderlines();
        const pos_config = self.config;
        const allow_order = pos_config.pos_allow_order;
        const deny_order = Number(pos_config.pos_deny_order) || 0;
        let call_super = true;

        if (pos_config.pos_display_stock) {
            const showSpecific = pos_config.show_stock_location === 'specific';
            let activeLocationIds = [];
            if (showSpecific) {
                const loc = self.custom_stock_locations?.[0];
                if (loc?.id) {
                    activeLocationIds = [loc.id];
                } else if (pos_config.stock_location_id?.id) {
                    activeLocationIds = [pos_config.stock_location_id.id];
                }
            }

            const allProducts = self.models['product.product'].getAll?.() || [];
            const availableByProduct = {};
            for (const p of allProducts) {
                if (p.isCombo && p.isCombo()) {
                    continue;
                }

                if (!(p.type === 'consu' && p.is_storable)) {
                    continue;
                }
                const quants = parseQuantTextSafe(p.quant_text);
                let avail = 0;

                if (pos_config.pos_stock_type === 'onhand') {
                    if (Object.keys(quants).length) {
                        if (activeLocationIds.length) {
                            for (const locId of activeLocationIds) {
                                const row = quants[locId];
                                if (row && row[0] != null) avail += row[0];
                            }
                        } else {
                            for (const k in quants) {
                                const row = quants[k];
                                if (row && row[0] != null) avail += row[0];
                            }
                        }
                    } else {
                        avail += (p.qty_available ?? p.bi_on_hand ?? p.qty ?? 0);
                    }
                } else { 
                    if (Object.keys(quants).length) {
                        if (activeLocationIds.length) {
                            for (const locId of activeLocationIds) {
                                const row = quants[locId];
                                if (row && row[3] != null) avail += row[3];
                            }
                        } else {
                            for (const k in quants) {
                                const row = quants[k];
                                if (row && row[3] != null) avail += row[3];
                            }
                        }
                    } else {
                        avail += (p.virtual_available ?? p.bi_available ?? p.qty_available ?? 0);
                    }
                }
                availableByProduct[p.id] = avail;
            }

            const usedByProduct = {};
            for (const line of lines) {
                const prd = line.product || line.product_id;
                if (!prd) continue;
                if (prd.isCombo && prd.isCombo()) {
                    continue;
                }
                const pid = prd.id;
                usedByProduct[pid] = (usedByProduct[pid] || 0) + (line.qty || 0);
            }

            for (const [pidStr, usedQty] of Object.entries(usedByProduct)) {
                const pid = Number(pidStr);
                const avail = Number(availableByProduct[pid] ?? 0);
                const remaining = avail - usedQty;
                const product = self.models['product.product'].getBy('id', pid);

                if (!product) continue;

                if (product.type === 'service') continue;

                const excludedCategs = (pos_config.pos_stock_block_excluded_categ_ids || []).map(
                    (c) => (c && c.id !== undefined ? c.id : c)
                );
                const prodCategs = (product.pos_categ_ids || []).map(
                    (c) => (c && c.id !== undefined ? c.id : c)
                );
                if (prodCategs.some((id) => excludedCategs.includes(id))) continue;

                if (allow_order === false && avail < usedQty) {
                    call_super = false;
                    self.dialog.add(AlertDialog, {
                        title: _t('Deny Order'),
                        body: _t(`Deny Order (${product.display_name}) is Out of Stock.`),
                    });
                }
                if (allow_order === true && remaining < deny_order) {
                    call_super = false;
                    self.dialog.add(AlertDialog, {
                        title: _t('Deny Order'),
                        body: _t(`Deny Order (${product.display_name}) is Out of Stock.`),
                    });
                }

                if (!call_super) break;
            }
        }
        if (call_super) {
            super.pay();
        }
    }
});

patch(ProductScreen.prototype, {
    setup() {
        super.setup();

        this.state = useState({
            ...this.state,
            stockByProductTmplId: {},
        });

        var self = this;
        self.pos.onNotified = getOnNotified(self.pos.bus, self.pos.config.access_token);
        if (self.pos.config.pos_display_stock) {
            self.pos.onNotified("PRODUCT_MODIFIED", (payload) => {
                if (payload['product.product'] && payload['product.product'].length > 0) {
                    for (const productData of payload['product.product']) {
                        const existingProduct = self.pos.models['product.product'].getBy('id', productData.id);
                        if (existingProduct) {
                            existingProduct.qty_available = productData.qty_available;
                            existingProduct.virtual_available = productData.virtual_available;
                            existingProduct.quant_text = productData.quant_text;
                            existingProduct.incoming_qty = productData.incoming_qty;
                            existingProduct.outgoing_qty = productData.outgoing_qty;
                        }
                    }
                }
                this._recomputeTemplateStock();
            });
        }

        const updateCss = () => {
            const config = this.pos.config;
            const color_background = config.color_background || "#4caf50";
            const font_color = config.font_background || "#ffffff";
            const stockType = config.pos_stock_type;
            const position = config.stock_position;
            const classMap = {
                'top_left': ['qty-left-label', 'qty-image-label'],
                'top_right': ['qty-tright-label'],
                'bottom_right': ['qty-bright-label'],
            };
            const labels = classMap[position] || [];

            labels.forEach(labelClass => {
                const elems = document.getElementsByClassName(labelClass);
                Array.from(elems).forEach(el => {
                    el.style.backgroundColor = color_background;
                    el.style.color = font_color;
                    if (Number(el.innerText) <= 0) {
                        el.classList.add('out-of-stock-qty');
                    } else {
                        el.classList.remove('out-of-stock-qty');
                    }
                });
            });
        };

        useEffect(() => {
            this._recomputeTemplateStock();
            updateCss();
        }, () => [this.currentOrder?.lines.map(l => [l.id, l.qty]), this.state.stockByProductTmplId]);
    },

    _recomputeTemplateStock() {
        const pos = this.pos;
        if (!pos) {
            this.state.stockByProductTmplId = {};
            return;
        }

        const config = pos.config || {};
        const showSpecific = config.show_stock_location === 'specific';
        const stockType = config.pos_stock_type;
        const allProducts = pos.models?.['product.product']?.getAll?.() || [];
        const orderTmplQty = sumOrderQtyByTemplate(this.currentOrder);

        let activeLocationIds = [];
        if (showSpecific) {
            const loc = pos.custom_stock_locations?.[0];
            if (loc?.id) {
                activeLocationIds = [loc.id];
            } else if (config.stock_location_id?.id) {
                activeLocationIds = [config.stock_location_id.id];
            }
        } else {
            activeLocationIds = [];
        }

        const byTmpl = {};

        for (const p of allProducts) {
            if (p.type === 'service') continue;
            const tmplId = p.product_tmpl_id?.id || p.raw?.product_tmpl_id?.id;
            if (!tmplId) continue;
            let addValue = 0;
            const quants = parseQuantTextSafe(p.quant_text);
            if (stockType === 'onhand') {
                if (Object.keys(quants).length) {
                    if (activeLocationIds.length) {
                        for (const locId of activeLocationIds) {
                            const row = quants[locId];
                            if (row && row[0] != null) addValue += row[0];
                        }
                    } else {
                        for (const k in quants) {
                            const row = quants[k];
                            if (row && row[0] != null) addValue += row[0];
                        }
                    }
                } else addValue += p.qty_available || 0;
            } else if (stockType === 'available') {
                if (Object.keys(quants).length) {
                    if (activeLocationIds.length) {
                        for (const locId of activeLocationIds) {
                            const row = quants[locId];
                            if (row && row[3] != null) addValue += row[3];
                        }
                    } else {
                        for (const k in quants) {
                            const row = quants[k];
                            if (row && row[3] != null) addValue += row[3];
                        }
                    }
                } else addValue += p.qty_available || 0;
            }
            byTmpl[tmplId] = (byTmpl[tmplId] || 0) + addValue;
        }
        
        for (const tmplIdStr in orderTmplQty) {
            const tmplId = Number(tmplIdStr);
            const minus = orderTmplQty[tmplIdStr] || 0;
            byTmpl[tmplId] = (byTmpl[tmplId] || 0) - minus;
        }
        this.state.stockByProductTmplId = byTmpl;
    },

    addProductToOrder(product) {
        if (product.isCombo && product.isCombo()) {
            super.addProductToOrder(product);
            return;
        }
        
        const tmplId = product.id;
        this._recomputeTemplateStock();

        if (product.type === 'service') {
            super.addProductToOrder(product);
            return;
        }

        const stock = this.state.stockByProductTmplId[tmplId];
        const config = this.pos.config;
        const excludedCategs = (config.pos_stock_block_excluded_categ_ids || []).map(
            (c) => (c && c.id !== undefined ? c.id : c)
        );
        const prodCategs = (product.pos_categ_ids || []).map(
            (c) => (c && c.id !== undefined ? c.id : c)
        );
        const isExcluded = prodCategs.some((id) => excludedCategs.includes(id));
        if (!config.pos_allow_order && !isExcluded && stock <= 0) {
            this.env.services.dialog.add(AlertDialog, {
                title: _t("Out of Stock"),
                body: _t(`${product.display_name} is not available in stock.`),
            });
            return;
        }
        super.addProductToOrder(product);
    }
});
