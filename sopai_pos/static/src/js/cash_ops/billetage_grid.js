/** @odoo-module **/

import { Component } from "@odoo/owl";

// Coupures FCFA (XOF), du plus grand au plus petit — alignées sur
// cash_reserve.DENOMINATIONS.
export const SOPAI_DENOMS = [10000, 5000, 2000, 1000, 500, 250, 200, 100, 50, 25, 10, 5];

/** Total d'un billetage {coupure: nombre}. */
export function billetageTotal(counts) {
    let total = 0;
    for (const denom of SOPAI_DENOMS) {
        total += (parseInt(counts[denom]) || 0) * denom;
    }
    return total;
}

/** Lignes non nulles d'un billetage, pour l'impression : [{denom, count, amount}]. */
export function billetageLines(counts) {
    const lines = [];
    for (const denom of SOPAI_DENOMS) {
        const count = parseInt(counts[denom]) || 0;
        if (count > 0) {
            lines.push({ denom, count, amount: denom * count });
        }
    }
    return lines;
}

/**
 * Grille de saisie d'un billetage. Le parent fournit l'objet réactif
 * ``counts`` ({coupure: nombre}) ; la grille le mute directement.
 */
export class SopaiBilletageGrid extends Component {
    static template = "sopai_pos.BilletageGrid";
    static props = {
        counts: Object,
        title: { type: String, optional: true },
    };

    setup() {
        this.denoms = SOPAI_DENOMS;
    }

    setCount(denom, ev) {
        const v = parseInt(ev.target.value);
        this.props.counts[denom] = !v || v < 0 ? 0 : v;
    }

    get total() {
        return billetageTotal(this.props.counts);
    }
}
