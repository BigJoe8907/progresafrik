/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { ClosePosPopup } from "@point_of_sale/app/components/popups/closing_popup/closing_popup";

// Billetage obligatoire à la CLÔTURE : on bloque la validation tant que le
// détail des espèces (popup « Détails ») n'a pas été saisi. Le popup stocke
// this.moneyDetails uniquement après passage par le billetage.
// (À l'ouverture, le billetage est géré par le popup SOPAI dédié —
// voir cash_ops/opening_popup.js.)

patch(ClosePosPopup.prototype, {
    async confirm() {
        if (this.pos.config.cash_control && !this.moneyDetails) {
            this.dialog.add(AlertDialog, {
                title: _t("Billetage obligatoire"),
                body: _t(
                    "Veuillez saisir le détail des espèces (billetage) en cliquant sur « Détails » avant de fermer la caisse."
                ),
            });
            return;
        }
        return super.confirm(...arguments);
    },
});
