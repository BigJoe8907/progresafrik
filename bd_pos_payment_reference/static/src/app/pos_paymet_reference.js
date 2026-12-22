/** @odoo-module */
import { PosPayment } from "@point_of_sale/app/models/pos_payment";
import { patch } from "@web/core/utils/patch";

patch(PosPayment.prototype, {
     setup(vals) {
          console.log("Invalid Delta:");
          super.setup(...arguments);
          this.payment_reference = vals.payment_reference || '';
          this.other_details = vals.other_details || '';

     },


     set_payment_reference(Name1, Name2) {
          this.payment_reference = Name1
          this.other_details = Name2
     },

});