/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { Navbar } from "@point_of_sale/app/components/navbar/navbar";
import { SopaiCashOutPopup } from "@sopai_pos/js/cash_ops/cash_out_popup";

// Opérations de caisse SOPAI dans le menu du POS : « Sortie recette » et
// « Sortie fond de caisse ». Le Cash In/Out natif reste disponible pour
// les mouvements divers.
patch(Navbar.prototype, {
    sopaiOpenCashOut(operation) {
        this.dialog.add(SopaiCashOutPopup, { operation });
    },
});
