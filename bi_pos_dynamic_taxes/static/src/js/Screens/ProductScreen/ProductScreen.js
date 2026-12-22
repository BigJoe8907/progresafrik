/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { OrderSummary } from "@point_of_sale/app/screens/product_screen/order_summary/order_summary";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { useService } from "@web/core/utils/hooks";
import { AlertDialog, } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";

patch(OrderSummary.prototype, {
    setup() {
        super.setup();
        this.pos=usePos();
    },
    _setValue(val) {
        const { numpadMode } = this.pos;
        const selectedLine = this.currentOrder.getSelectedOrderline();
        if (selectedLine) {
            if (numpadMode === "quantity") {
                if (val === "remove") {
                    this.currentOrder.removeOrderline(selectedLine);
                } else {
                    const result = selectedLine.setQuantity(val);
                    if (this.pos.config.modify_taxes_line) {
                        if(selectedLine){
                            var tax = 0;
                            var tax_str = '';
                            for(var a of this.pos.taxes){
                                for(var b of selectedLine.tax_id_include_base){
                                    if(b == a.id){
                                        tax_str = tax_str + a.name + '  , ';
                                        let percentage_tax = selectedLine.price_unit * a.amount /100;
                                        let percentage_tax_qty = percentage_tax * selectedLine.qty;
                                        tax = tax + percentage_tax_qty;
                                    }
                                }
                            }
                            selectedLine.set_all_tax(tax);
                            selectedLine.set_tax_string(tax_str);
                        }
                    }
                    if (!result) {
                        this.numberBuffer.reset();
                    }
                }
            } else if (numpadMode === "discount") {
                selectedLine.setDiscount(val);
            } else if (numpadMode === "price") {
                selectedLine.price_type = "manual";
                selectedLine.setUnitPrice(val);
                if (this.pos.config.modify_taxes_line) {
                    if(selectedLine){
                        var tax = 0;
                        var tax_str = '';
                        for(var a of this.pos.taxes){
                            for(var b of selectedLine.tax_id_include_base){
                                if(b == a.id){
                                    tax_str = tax_str + a.name + '  , ';
                                    let percentage_tax = selectedLine.price * a.amount /100;
                                    let percentage_tax_qty = percentage_tax * selectedLine.quantity;
                                    tax = tax + percentage_tax_qty;
                                }
                            }
                        }
                        selectedLine.set_all_tax(tax);
                        selectedLine.set_tax_string(tax_str);
                    }
                }
            }
        }
    }
});
