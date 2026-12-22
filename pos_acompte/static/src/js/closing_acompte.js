/** @odoo-module **/

import { onWillStart, useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { ClosePosPopup } from "@point_of_sale/app/components/popups/closing_popup/closing_popup";

/**
 * Acomptes de la session dans l'écran de clôture.
 *
 * Le récapitulatif natif se construit à partir des `pos.payment` : les
 * acomptes n'en créent aucun (pas de commande POS, donc pas de reçu
 * normalisé) et n'y figurent donc jamais. Ce bloc les ajoute, ventilés par
 * mode de paiement.
 *
 * Les acomptes en espèces sont déjà compris dans le montant attendu au
 * décompte, les autres non : le bloc le rappelle pour éviter que le caissier
 * cherche dans le tiroir de l'argent arrivé par Mobile Money.
 */
patch(ClosePosPopup.prototype, {
    setup() {
        super.setup(...arguments);
        this.acompteState = useState({ recap: null });
        onWillStart(async () => {
            // Best-effort : la clôture ne doit jamais être bloquée par ce bloc.
            try {
                const data = await this.pos.data.call(
                    "pos.session",
                    "get_acompte_session_recap",
                    [this.pos.session.id]
                );
                if (data && data.recap && data.recap.count) {
                    this.acompteState.recap = data.recap;
                }
            } catch (error) {
                console.error("get_acompte_session_recap:", error);
                this.acompteState.recap = null;
            }
        });
    },

    formatAcompte(amount) {
        return this.env.utils.formatCurrency(amount || 0);
    },
});
