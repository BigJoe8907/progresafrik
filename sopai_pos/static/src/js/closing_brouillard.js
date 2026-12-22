/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { parseFloat } from "@web/views/fields/parsers";
import { ClosePosPopup } from "@point_of_sale/app/components/popups/closing_popup/closing_popup";

const BROUILLARD_REPORT = "sopai_pos.action_report_pos_session_brouillard";

patch(ClosePosPopup.prototype, {
    // À la clôture, le bouton « Brouillard de caisse » : on persiste d'abord
    // le comptage de clôture (montant compté + billetage) pour que le
    // brouillard sorte COMPLET (billetage de clôture + écart), SANS fermer la
    // session, puis on l'imprime.
    async downloadSalesReport() {
        const session = this.pos.session;
        try {
            if (this.pos.config.cash_control && this.props.default_cash_details) {
                const counted = this.state.payments[this.props.default_cash_details.id].counted;
                await this.pos.data.call(
                    "pos.session",
                    "post_closing_cash_details",
                    [session.id],
                    { counted_cash: parseFloat(counted || "0") }
                );
            }
            await this.pos.data.call(
                "pos.session",
                "update_closing_control_state_session",
                [session.id, this.state.notes]
            );
        } catch (e) {
            // on imprime quand même l'état disponible
        }
        return this.report.doAction(BROUILLARD_REPORT, [session.id]);
    },

    // Tentative d'impression automatique après la fermeture effective
    // (best-effort ; n'interrompt jamais la fermeture).
    async closeSession() {
        const sessionId = this.pos.session.id;
        const result = await super.closeSession(...arguments);
        try {
            if (this.pos.session && this.pos.session.state === "closed") {
                await this.report.doAction(BROUILLARD_REPORT, [sessionId]);
            }
        } catch (e) {
            // ignore : la fermeture a déjà réussi
        }
        return result;
    },
});
