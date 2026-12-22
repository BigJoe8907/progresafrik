/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { _t } from "@web/core/l10n/translation";

patch(PosStore.prototype, {
	 async processServerData() {
		await super.processServerData();
		this.taxes = this.models['account.tax'].getAll();
		this.bi_taxes_data = [];
		for(var taxes of this.taxes){
			for(var bi_taxes of this.config.taxes_ids){
				if(taxes.id == bi_taxes.id){
					if(taxes.type_tax_use == 'sale'){
						this.bi_taxes_data.push(taxes);
					}
				}
			}
		}
		await this.loadTaxesTypeId();
	},
	loadTaxesTypeId(){
		this.bi_taxes_by_id = {};
		for(let type of this.bi_taxes_data){
			this.bi_taxes_by_id[type.id] = type;
		}
	},

	async addLineToCurrentOrder(vals, opts = {}, configure = true) {
        let res = await super.addLineToCurrentOrder(vals, opts, configure);
        let order = this.getOrder()
        let selected_orderline = order.getSelectedOrderline()
        if (this.config.modify_taxes_line && selected_orderline) {

            var all_selected_added = []

            if (selected_orderline.product_id){

                for (var data of selected_orderline.product_id.taxes_id){
                    all_selected_added.push(data.id)
                }
                var tax_include_base = selected_orderline.tax_id_include_base;
                if (selected_orderline.tax_id_include_base){

                    for (var selected_ids of tax_include_base){
                        all_selected_added.push(selected_ids.id);
                    }
                }
                let unique = [];
                for (var i = 0; i < all_selected_added.length; i++) {
                    if (unique.indexOf(all_selected_added[i]) === -1) {
                        unique.push(all_selected_added[i]);
                    }
                }
                let filteredList = unique.filter(item => !Number.isNaN(item));

                let final_tax_data = []
                let prod_tax_data = []
                for (var bi_tax of this.bi_taxes_data){
                    for (var prod_tax of filteredList){
                        if (prod_tax == bi_tax.id){
                            final_tax_data.push(bi_tax.id)
                            prod_tax_data.push(bi_tax)
                        }
                    }
                }

                if(selected_orderline){

                    var tax = 0;
                    var tax_str = '';

                    for (var a of prod_tax_data){
                        tax_str = tax_str + a.name + '  , ';
                        let percentage_tax = selected_orderline.price_unit * a.amount /100;
                        let percentage_tax_qty = percentage_tax * selected_orderline.qty;
                        tax = tax + percentage_tax_qty;
                    }

                    
                    selected_orderline.set_all_tax(tax);
                    selected_orderline.set_tax_string(tax_str);

                }

                let myJSON = JSON.stringify(final_tax_data);
                selected_orderline.set_tax_id_include_base(myJSON);
            }
            
        }
        return res
    },
});
