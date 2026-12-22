/** @odoo-module **/

import { PivotController } from "@web/views/pivot/pivot_controller";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";

patch(PivotController.prototype, {
    setup() {
        super.setup(...arguments);
        this.action = useService("action");
    },
    
    async onClickRapportCA() {
        this.action.doAction({
            name: "Générer Rapport CA",
            type: "ir.actions.act_window",
            res_model: "rapport.ca.wizard",
            view_mode: "form",
            views: [[false, "form"]],
            target: "new",
        });
    }
});
