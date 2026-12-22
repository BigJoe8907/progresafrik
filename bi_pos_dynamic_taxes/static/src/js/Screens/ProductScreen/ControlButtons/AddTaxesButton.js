/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { TaxesTypePopup } from "@bi_pos_dynamic_taxes/js/Popups/TaxesTypePopup";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";

import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";
import { patch } from "@web/core/utils/patch";

patch(ControlButtons.prototype, {
    async onClickTax() {
        if (this.pos.getOrder().getSelectedOrderline()) {
            const { confirmed , payload } = await this.dialog.add(TaxesTypePopup, {
                                                    title: _t('Select Taxes Need To Apply')});
        }
        else {
            alert("Please Select Product First..!!")
        }
    }
})
