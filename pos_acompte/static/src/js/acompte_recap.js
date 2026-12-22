/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { Dialog } from "@web/core/dialog/dialog";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";

/**
 * Récapitulatif des acomptes de la session.
 *
 * Un acompte ne crée aucune commande POS, et seuls les acomptes en espèces
 * génèrent une ligne de caisse : les acomptes Mobile Money, MOOV ou chèque
 * n'apparaissent donc dans AUCUN total de session. Cet écran les rend
 * visibles au caissier sans attendre la clôture.
 *
 * Purement informatif : le total espèces est déjà compris dans le fonds de
 * caisse attendu, les autres modes ne le sont pas — d'où la séparation.
 */
export class PosAcompteRecapPopup extends Component {
    static template = "pos_acompte.AcompteRecapPopup";
    static components = { Dialog };
    static props = { close: Function };

    setup() {
        this.pos = usePos();
        this.notification = useService("notification");
        this.state = useState({ loading: true, recap: null, detail: [] });
        onWillStart(async () => {
            try {
                const data = await this.pos.data.call(
                    "pos.session",
                    "get_acompte_session_recap",
                    [this.pos.session.id]
                );
                if (data) {
                    this.state.recap = data.recap;
                    this.state.detail = data.detail || [];
                }
            } catch (error) {
                console.error("get_acompte_session_recap:", error);
                this.notification.add(
                    "Impossible de charger les acomptes de la session.",
                    { type: "danger" }
                );
            } finally {
                this.state.loading = false;
            }
        });
    }

    format(amount) {
        return this.env.utils.formatCurrency(amount || 0);
    }
}
