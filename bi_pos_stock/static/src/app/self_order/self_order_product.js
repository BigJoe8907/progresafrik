/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { ProductCard } from "@point_of_sale/app/components/product_card/product_card";
import { useService, useForwardRefToParent } from "@web/core/utils/hooks";
import { BiWarningPopup } from "@bi_pos_stock/app/self_order/bi_warning_popup";
import { SelfOrder } from "@pos_self_order/app/self_order_service";
import { useSelfOrder } from "@pos_self_order/app/self_order_service";


patch(SelfOrder.prototype, {
    async setup(...args) {
        await super.setup(...args);
        var self = this;
        self.change_css();

    },

    async confirmOrder() {
        var self = this;
        let order = this.currentOrder;
        let lines = order.lines;
        let config = self.config;
        let allow_order = config.pos_allow_order;
        let deny_order= config.pos_deny_order || 0;
        let call_super = true;
        let location = config.raw.stock_location_id
        if(config.pos_display_stock){
            let prod_used_qty = {};
            for (var line of lines){
                let prd = self.models["product.product"].getBy("id",line.product_id.id);
                if (config.show_stock_location == 'all'){
                    if (config.pos_stock_type == 'onhand'){
                        prd['bi_on_hand'] = 0;
                        let loc_onhand = JSON.parse(prd.quant_text);
                        for (var data in loc_onhand){
                            if(location == parseInt(data)){
                                prd['bi_on_hand'] = loc_onhand[data][0];
                            }
                        }

                    }
                    if (config.pos_stock_type == 'available'){
                        let loc_available = JSON.parse(prd.quant_text);
                        prd['bi_available'] = 0;
                        let total = 0;
                        let out = 0;
                        let inc = 0;
                        for (var data in loc_available){
                            if(location == data){
                                total += loc_available[data][3];
                                if(loc_available[data][1]){
                                    out += loc_available[data][1];
                                }
                                if(loc_available[data][2]){
                                    inc += loc_available[data][2];
                                }
                                let final_data = (total + inc)
                                prd['bi_available'] = final_data;
                                prd['virtual_available'] = final_data;
                            }
                        }
                    }
                }
                else{
                    prd['bi_on_hand'] = (prd.qty_available);
                    prd['bi_available'] = (prd.virtual_available);
                }
                if (prd.type == 'consu'){
                    if(config.pos_stock_type == 'onhand'){
                        if(prd.id in prod_used_qty){
                            let old_qty = prod_used_qty[prd.id][1];
                            prod_used_qty[prd.id] = [prd.qty_available,line.qty+old_qty]
                        }else{
                            prod_used_qty[prd.id] = [prd.qty_available,line.qty]
                        }
                    }
                    if(config.pos_stock_type == 'available'){
                        if(prd.id in prod_used_qty){
                            let old_qty = prod_used_qty[prd.id][1];
                            prod_used_qty[prd.id] = [prd.virtual_available,line.qty+old_qty]
                        }else{
                            prod_used_qty[prd.id] = [prd.virtual_available,line.qty]
                        }
                    }
                }
            }
            for (var pq in prod_used_qty){
                let product = self.models["product.product"].getBy("id",pq)
                if (allow_order == false && prod_used_qty[pq][0] < prod_used_qty[pq][1]){
                    call_super = false;
                    self.dialog.add(BiWarningPopup, {
                        product: product,
                        name: product.name,
                        quantity: 1,
                    });
                }
                let check = prod_used_qty[pq][0] - prod_used_qty[pq][1];
                if (allow_order == true && check < deny_order){
                    call_super = false;
                    self.env.services.dialog.add(BiWarningPopup, {
                        product: product,
                        name: product.name,
                        quantity: 1,

                    });
                }
            }
        }
        if(call_super){
            super.confirmOrder();
        }
    },


    change_css(){
        var self = this;
        let order=self;
        if(order){
            var interval = setInterval(function () {
                let config = self.config;
                let color_background = false;
                let font_color = false;


                if(config.pos_stock_type == 'onhand' || config.pos_stock_type == 'available'){
                    if (config.stock_position == 'top_left'){
                        if(color_background){
                            document.querySelectorAll('.qty-left-label, .qty-image-label').forEach(elem => {
                                elem.style.backgroundColor = color_background;
                                elem.style.color = font_color;
                            });

                        }else{
                            document.querySelectorAll('.qty-left-label, .qty-image-label').forEach(elem => {
                                elem.style.backgroundColor = "#4caf50";
                                elem.style.color = '#ffffff';
                            });
                        }

                    }
                    if (config.stock_position == 'top_right'){
                        if(color_background){
                            document.querySelectorAll('.qty-tright-label, .qty-image-label').forEach(elem => {
                                elem.style.backgroundColor = color_background;
                                elem.style.color = font_color;
                            });
                        }
                        else{
                            document.querySelectorAll('.qty-tright-label, .qty-image-label').forEach(elem => {
                                elem.style.backgroundColor = '#4caf50';
                                elem.style.color = "#ffffff";
                            });
                        }
                    }
                    if (config.stock_position == 'bottom_right'){
                        if(color_background){
                            document.querySelectorAll('.qty-bright-label, .qty-image-label').forEach(elem => {
                                elem.style.backgroundColor = color_background;
                                elem.style.color = font_color;
                            });

                        }
                        else{
                            document.querySelectorAll('.qty-bright-label, .qty-image-label').forEach(elem => {
                                elem.style.backgroundColor = '#4caf50';
                                elem.style.color = "#ffffff";
                            });
                        }
                    }
                }
            },1200)
        }
    },
});

patch(ProductCard.prototype, {
    setup() {
        super.setup()        
        var self = this;        
        this.dialog = useService("dialog");
        this.selfOrder = useSelfOrder();
    },

    async selectProduct(qty = 1){
        const product = this.props.product;
        if (this.selfOrder.config.display_stock && product.type == 'consu'){
            if (this.selfOrder.config.stock_type == "onhand"){
                if (product.qty_available > 0){
                    super.selectProduct(qty)
                    product.qty_available -= 1
                }else{
                    this.dialog.add(BiWarningPopup, {
                        product: this.props.product,
                        name: this.props.product.name,
                        quantity: 1,
                    });
                }
            }else if (this.selfOrder.config.stock_type == "virtual"){
                if (product.virtual_available > 0){
                    super.selectProduct(qty)
                    product.virtual_available -= 1
                }else{
                    this.dialog.add(BiWarningPopup, {
                        product: this.props.product,
                        name: this.props.product.name,
                        quantity: 1,
                    });
                }
            }else if(this.selfOrder.config.stock_type == "both"){
                if (product.qty_available > 0){
                    super.selectProduct(qty)
                    product.qty_available -= 1
                }else if (product.virtual_available > 0){
                    super.selectProduct(qty)
                    product.virtual_available -= 1

                }else{
                    this.dialog.add(BiWarningPopup, {
                        product: this.props.product,
                        name: this.props.product.name,
                        quantity: 1,
                    });
                }
            }else{
                super.selectProduct(qty)
            }
        }else{
            super.selectProduct(qty)
        }
    }
});
