/** @odoo-module **/

import { onWillStart } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { OpeningControlPopup } from "@point_of_sale/app/components/popups/opening_control_popup/opening_control_popup";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import {
    SopaiBilletageGrid,
    billetageTotal,
    billetageLines,
} from "@sopai_pos/js/cash_ops/billetage_grid";

/**
 * Ouverture de caisse SOPAI (procédure CAI-002) : le billetage du fonds de
 * caisse est pré-rempli depuis le dernier bon de réapprovisionnement
 * EXÉCUTÉ (module Réserve de monnaie). Le montant d'ouverture découle du
 * billetage — pas de saisie libre.
 */
export class SopaiOpeningPopup extends OpeningControlPopup {
    static template = "sopai_pos.OpeningControlPopup";
    static components = { ...OpeningControlPopup.components, SopaiBilletageGrid };

    setup() {
        super.setup();
        this.state.billetage = {}; // { coupure: nombre }
        this.state.fund = null;    // { fund, total, lines } ou null
        onWillStart(async () => {
            // Best-effort : si le module Réserve de monnaie n'est pas
            // installé ou qu'aucun appro n'a été exécuté, la grille reste
            // vide et la caissière saisit son billetage manuellement.
            try {
                const res = await this.pos.data.call(
                    "pos.session",
                    "sopai_fund_opening_billetage",
                    [this.pos.config.id]
                );
                if (res) {
                    this.state.fund = res;
                    for (const line of res.lines) {
                        this.state.billetage[line.denom] = line.qty;
                    }
                }
            } catch {
                this.state.fund = null;
            }
        });
    }

    get billetageTotal() {
        return billetageTotal(this.state.billetage);
    }

    async confirm() {
        const total = this.billetageTotal;
        if (total <= 0) {
            this.dialog.add(AlertDialog, {
                title: "Billetage obligatoire",
                body:
                    "Saisissez le détail des espèces du fonds de caisse " +
                    "(billetage) avant d'ouvrir la caisse.",
            });
            return;
        }
        // Notes au format reconnu par le brouillard de caisse
        // (« N x 1 000 CFA » par ligne).
        let notes = this.state.fund
            ? `Billetage d'ouverture (fonds ${this.state.fund.fund}) :\n`
            : "Billetage d'ouverture :\n";
        for (const line of billetageLines(this.state.billetage)) {
            notes += `\t${line.count} x ${this.env.utils.formatCurrency(line.denom)}\n`;
        }
        notes += `Total: ${this.env.utils.formatCurrency(total)}`;
        this.state.openingCash = String(total);
        this.state.notes = notes;
        // Ce que la caissière déclare avoir en main fait foi : on
        // l'enregistre comme comptage du fonds, sinon sa correction serait
        // perdue et l'ouverture du lendemain réafficherait la composition
        // théorique. Best-effort : sans module Réserve de monnaie ou sans
        // fonds rattaché, l'ouverture se déroule normalement.
        try {
            await this.pos.data.call(
                "pos.session",
                "sopai_record_fund_count",
                [this.pos.config.id, this.state.billetage, this.pos.session.id]
            );
        } catch (error) {
            console.error("sopai_record_fund_count:", error);
        }
        return super.confirm();
    }
}

patch(PosStore.prototype, {
    openOpeningControl() {
        // Sans contrôle des espèces, comportement natif.
        if (!this.config.cash_control) {
            return super.openOpeningControl(...arguments);
        }
        if (this.shouldShowOpeningControl()) {
            this.dialog.add(
                SopaiOpeningPopup,
                {},
                {
                    onClose: () => {
                        if (
                            this.session.state !== "opened" &&
                            this.router.state.current === "ProductScreen"
                        ) {
                            this.closePos();
                        }
                    },
                }
            );
        }
    },
});
