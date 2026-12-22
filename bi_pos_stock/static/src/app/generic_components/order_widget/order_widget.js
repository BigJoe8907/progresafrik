/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { OrderDisplay } from "@point_of_sale/app/components/order_display/order_display";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";

patch(OrderDisplay.prototype, {
    setup() {
        super.setup();
        this.pos = usePos();
    },

    get orderlines(){
        const order = this.pos.selectedOrder;
        if (!order) return [];
        return order.lines || [];
    },

    get product_total(){
        const order = this.pos.selectedOrder;
        if (!order) return 0;
        return order.lines?.length || 0;
    },
});