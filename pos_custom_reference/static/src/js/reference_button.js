/** @odoo-module **/

import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { TextInputPopup } from "@point_of_sale/app/components/popups/text_input_popup/text_input_popup";
import { makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";

// === LE COMPOSANT ===
class ReferenceButton extends Component {
    static template = "pos_custom_reference.ReferenceButton";

    setup() {
        this.pos = usePos();
        this.dialog = useService("dialog");
    }

    async onClick() {
        const order = this.pos.get_order();
        if (!order) return;

        const currentRef = order.x_reference || "";

        const { confirmed, payload: reference } = await makeAwaitable(this.dialog, TextInputPopup, {
            title: _t("Référence client / commande"),
            startingValue: currentRef,
            placeholder: _t("Ex: BC12345, BL789, REF-ABC..."),
            confirmText: _t("Valider"),
            cancelText: _t("Annuler"),
        });

        if (confirmed) {
            order.x_reference = reference?.trim() || false;
            this.pos.showNotification(
                reference?.trim() ? _t("Référence enregistrée") : _t("Référence supprimée"),
                2000
            );
        }
    }
}

// ENREGISTREMENT OBLIGATOIRE DANS LE REGISTRE POS
registry.category("pos_components").add("ReferenceButton", ReferenceButton);