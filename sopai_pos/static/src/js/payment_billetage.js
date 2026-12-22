/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";

// Coupures F CFA (BEAC/BCEAO), du plus grand au plus petit.
export const SOPAI_DENOMS = [10000, 5000, 2000, 1000, 500, 200, 100, 50, 25, 10, 5];

// Popup de billetage : la caissière saisit les coupures REÇUES du client ;
// le total doit égaler le montant espèces remis.
export class BilletagePopup extends Component {
    static template = "sopai_pos.BilletagePopup";
    static components = { Dialog };
    static props = {
        required: { type: Number },
        title: { type: String, optional: true },
        getPayload: Function,
        close: Function,
    };
    setup() {
        this.denoms = SOPAI_DENOMS;
        this.state = useState({ counts: {} });
    }
    setCount(denom, value) {
        this.state.counts[denom] = Math.max(0, parseInt(value || "0", 10) || 0);
    }
    lineAmount(denom) {
        return denom * (this.state.counts[denom] || 0);
    }
    get total() {
        return this.denoms.reduce((s, d) => s + this.lineAmount(d), 0);
    }
    get isValid() {
        return this.total === Math.round(this.props.required);
    }
    confirm() {
        if (!this.isValid) {
            return;
        }
        this.props.getPayload({ counts: { ...this.state.counts }, total: this.total });
        this.props.close();
    }
}

function formatBilletage(counts) {
    return Object.keys(counts)
        .map(Number)
        .filter((d) => counts[d] > 0)
        .sort((a, b) => b - a)
        .map((d) => `${counts[d]} x ${d} CFA`)
        .join("\n");
}

// Décomposition (proposée) de la monnaie rendue, plus grandes coupures d'abord.
function greedyChange(amount) {
    const counts = {};
    let rest = Math.round(amount);
    for (const d of SOPAI_DENOMS) {
        if (rest <= 0) {
            break;
        }
        const n = Math.floor(rest / d);
        if (n > 0) {
            counts[d] = n;
            rest -= n * d;
        }
    }
    return counts;
}

patch(PaymentScreen.prototype, {
    async validateOrder(isForceValidate) {
        const order = this.currentOrder;
        const cashLines = (order.payment_ids || []).filter(
            (l) => l.payment_method_id && l.payment_method_id.is_cash_count
        );
        if (cashLines.length && !order.sopai_received_billetage) {
            const received = cashLines.reduce((s, l) => s + (l.amount || 0), 0);
            if (received > 0) {
                const payload = await makeAwaitable(this.dialog, BilletagePopup, {
                    required: received,
                    title: _t("Billetage — espèces reçues du client"),
                });
                if (!payload) {
                    // Billetage obligatoire : on interrompt la validation.
                    return;
                }
                order.sopai_received_billetage = formatBilletage(payload.counts);
                const due = order.getTotalWithTax();
                const change = Math.max(0, received - due);
                order.sopai_change_billetage = formatBilletage(greedyChange(change));
            }
        }
        return super.validateOrder(...arguments);
    },
});
