 /** @odoo-module */

import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { useService } from "@web/core/utils/hooks";
import { useRef, useState, onWillStart, Component, onMounted } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { Dialog } from "@web/core/dialog/dialog";

export class TaxesTypePopup extends Component {
    static template = "bi_pos_dynamic_taxes.TaxesTypePopup";
    static props = {
        title: String,
        close : Function,
    }
    static components = { Dialog };
    setup() {
        super.setup(...arguments);
        this.pos = usePos();
        let order = this.pos.getOrder();
        this.state = useState({ highlighted_tax: []});
        onMounted(() => this.enter());
    }
    enter(){
        var selected_orderline = this.pos.getOrder().getSelectedOrderline();
        if (selected_orderline) {
            var tax_include_base = selected_orderline.get_tax_id_include_base();
            if (!tax_include_base == ""){
                var tax_data = JSON.parse(tax_include_base)
                if (tax_data) {
                    tax_data.forEach(function(selected_tax_id_include_base){

                        document.querySelectorAll(".child").forEach(function(element) {
                            if (element.getAttribute("data-id") == selected_tax_id_include_base) {
                                element.classList.add('highlight');
                            }
                        });
                    });
                }
            }
        }
    }
    async highlight_tax(event) {
        const target = event.currentTarget;

        if (target.classList.contains("highlight")) {
            target.classList.remove("highlight");
        } else {
            target.classList.add("highlight");
        }
    }
    async set_tax(){
        var order = this.pos.selectedOrder;
        var orderline = order.getSelectedOrderline()
        await this.save_tax();
        // this.props.close({ confirmed: true, payload: null });
    }
    save_tax(){
        var self = this;
        var current_order = self.pos.getOrder();
        var selected_orderline = current_order.getSelectedOrderline()
        // var data = current_order.export_as_JSON();
        var all_selected_added = []
        var all_selected_added_base = []
        var selected_orderline_taxes_id = selected_orderline.product_id.taxes_id;
        selected_orderline_taxes_id.forEach(function(selected_ids_backend){
            all_selected_added.push(parseInt(selected_ids_backend));
            all_selected_added_base.push(parseInt(selected_ids_backend));
        });
        var highlight_data = []
        document.querySelectorAll("div.highlight").forEach(function(element) {
            all_selected_added.push(element.getAttribute("data-value"));
            highlight_data.push(element.getAttribute("data-value"));
        });
        let unique = [];
        for (var i = 0; i < all_selected_added.length; i++) {
            if (unique.indexOf(all_selected_added[i]) === -1) {
                unique.push(parseInt(all_selected_added[i]));
            }
        }
        var all_selected_added_config = []
        for(var config_data of  this.pos.bi_taxes_data){
            all_selected_added_config.push(config_data.id)
        }
        for(var a of unique){
            if(all_selected_added_base.indexOf(a) !== -1 && all_selected_added_config.indexOf(a) !== -1 && highlight_data.indexOf(a) === -1){
                 for(var i = 0; i < unique.length; i++){
                    if ( unique[i] === a) {
                        unique.splice(i, 1);
                    }
                 }
            }
        }
        // for (let rec_id of highlight_data) {
        //     // Convert to integer if needed
        //     let rec = parseInt(rec_id);

        //     // Check if this tax is already in orderline.tax_ids
        //     let already_exists = selected_orderline.tax_ids.some(tax => tax.id === rec);

        //     if (!already_exists) {
        //         let selected_tax = this.pos.models["account.tax"].getBy("id", rec);
        //         console.log("Adding new tax:", selected_tax);
        //         if (selected_tax) {
        //             selected_orderline.update({'tax_ids': [(4, selected_tax)]})
        //         }
        //         // You can now push or apply the tax as needed
        //     }
        // }
        // this.pos.get_order().trigger('change', this.pos.get_order());
        var tax = 0;
        var tax_str = '';
        for(var a of this.pos.taxes){
            for(var b of unique){
                if(b == a.id){
                    tax_str = tax_str + a.name + '  , ';
                    let percentage_tax = selected_orderline.price_unit * a.amount /100;
                    let percentage_tax_qty = percentage_tax * selected_orderline.qty;
                    tax = tax + percentage_tax_qty;
                }
            }
        }
        
        let filteredList = unique.filter(item => !Number.isNaN(item));

        let final_tax_data = []
        for (var bi_tax of this.pos.bi_taxes_data){
            for (var prod_tax of filteredList){
                if (prod_tax == bi_tax.id){
                    final_tax_data.push(bi_tax.id)
                }
            }
        }

        var myJSON = JSON.stringify(final_tax_data);

        selected_orderline.set_tax_id_include_base(JSON.stringify(final_tax_data));
        selected_orderline.set_all_tax(tax);
        selected_orderline.set_tax_string(tax_str);
        this.props.close()
    }

};
