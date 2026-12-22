/** @odoo-module */
import { registry } from "@web/core/registry";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { Component, onWillStart } from "@odoo/owl";

class LowStockLine extends Component {
    static template = "bi_pos_stock.LowStockLine";
    static props = {
        product: Object,
    };
}

export class LowStockProducts extends Component {
    static components = { LowStockLine };
    static template = "bi_pos_stock.LowStockProducts";

    setup() {
        this.pos = usePos();
        onWillStart(async () => {
            if(!this.pos.low_stock_products){
                await this.pos.getLowStockProducts();
            }
        });
    }

    back() {
        this.pos.navigate('ProductScreen');
    }
    
    get low_products(){
        return this.pos.low_stock_products || [];
    }
    
    get isSmall() {
        return window.innerWidth < 768;
    }
}
registry.category("pos_pages").add("LowStockProducts", {
    name: "LowStockProducts",
    component: LowStockProducts,
    route: `/pos/ui/${odoo.pos_config_id}/lowstock`,
    params: {},
});