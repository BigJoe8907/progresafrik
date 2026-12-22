/** @odoo-module */

import { Component, useExternalListener, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";

export class BiWarningPopup extends Component {
    static template = "bi_pos_restrict_stock.BiWarningPopup";
    static defaultProps = {
        confirmText: _t("Ok"),
        cancelKey: false,
        body: "",
    };

    setup() {
        super.setup();  
    }

    async order(){
        this.env.services.self_order.addToCart(this.props.product,1,"", {}, {})
        this.props.product.qty_available -= 1
        this.props.product.virtual_available -= 1
        this.props.close()
    }

    async getPayload() {
        return null;
    }
}
