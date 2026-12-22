/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { patch } from "@web/core/utils/patch";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";

/** Choix de l'acompte à imputer sur la vente. */
export class PosAcompteSelectPopup extends Component {
    static template = "pos_acompte.AcompteSelectPopup";
    static components = { Dialog };
    static props = {
        acomptes: Array,
        due: Number,
        partnerName: String,
        refund: { type: Boolean, optional: true },
        getPayload: Function,
        close: Function,
    };

    setup() {
        this.state = useState({ selectedId: null });
    }

    get selected() {
        return this.props.acomptes.find((a) => a.id === this.state.selectedId);
    }

    /** Montant imputé : le solde de l'acompte, plafonné au reste à payer. */
    amountFor(acompte) {
        if (this.props.refund) {
            return -Math.min(acompte.used, Math.abs(this.props.due));
        }
        return this.props.due > 0
            ? Math.min(acompte.residual, this.props.due)
            : acompte.residual;
    }

    select(acompte) {
        this.state.selectedId = acompte.id;
        this.props.getPayload({ ...acompte, amount: this.amountFor(acompte) });
        this.props.close();
    }

    cancel() {
        this.props.close();
    }
}

function orderDue(order) {
    if (typeof order.getDue === "function") {
        return order.getDue();
    }
    const total = typeof order.getTotalWithTax === "function"
        ? order.getTotalWithTax()
        : 0;
    const paid = typeof order.getTotalPaid === "function"
        ? order.getTotalPaid()
        : 0;
    return total - paid;
}

function orderPartner(order) {
    return (typeof order.getPartner === "function"
        ? order.getPartner()
        : order.partner_id) || null;
}

patch(PaymentScreen.prototype, {
    /**
     * Mode de paiement « Acompte » : on n'encaisse rien, on impute un acompte
     * déjà versé par le client. Le caissier choisit l'acompte ; le montant est
     * plafonné au solde disponible (le serveur refuse tout dépassement à la
     * validation, l'interface n'est pas une garantie).
     */
    async addNewPaymentLine(paymentMethod) {
        if (!paymentMethod || !paymentMethod.is_acompte) {
            return super.addNewPaymentLine(...arguments);
        }
        const order = this.currentOrder;
        const partner = orderPartner(order);
        if (!partner) {
            this.dialog.add(AlertDialog, {
                title: "Client obligatoire",
                body:
                    "Sélectionnez le client de la commande : un acompte est " +
                    "nominatif et ne peut régler que ses propres commandes.",
            });
            return false;
        }
        const due = orderDue(order);
        const refund = due < 0;
        let acomptes = [];
        try {
            acomptes = await this.pos.data.call(
                "pos.acompte",
                "get_partner_acomptes",
                [partner.id, refund]
            );
        } catch (error) {
            this.dialog.add(AlertDialog, {
                title: "Acomptes indisponibles",
                body:
                    error?.data?.message ||
                    error?.message ||
                    "Impossible de lire les acomptes du client (connexion ?).",
            });
            return false;
        }
        if (!acomptes.length) {
            this.dialog.add(AlertDialog, {
                title: "Aucun acompte",
                body: refund
                    ? `Aucun acompte imputé à recréditer pour ${partner.name}.`
                    : `${partner.name} n'a aucun acompte avec un solde disponible.`,
            });
            return false;
        }
        const chosen = await makeAwaitable(this.dialog, PosAcompteSelectPopup, {
            acomptes,
            due,
            partnerName: partner.name,
            refund,
        });
        if (!chosen) {
            return false;
        }
        const result = await super.addNewPaymentLine(...arguments);
        const line = (order.payment_ids || []).at(-1);
        if (line) {
            if (typeof line.setAmount === "function") {
                line.setAmount(chosen.amount);
            } else {
                line.amount = chosen.amount;
            }
            line.acompte_name = chosen.name;
        }
        // Au retrait, la vente est facturée : l'acompte est alors soldé par le
        // compte client (419100 / 411) à la clôture de session.
        if (!refund) {
            if (typeof order.setToInvoice === "function") {
                order.setToInvoice(true);
            } else if (typeof order.set_to_invoice === "function") {
                order.set_to_invoice(true);
            } else {
                order.to_invoice = true;
            }
        }
        return result;
    },

    /**
     * Garde-fou avant l'envoi : le solde d'un acompte peut avoir été consommé
     * ailleurs (autre caisse) depuis la sélection.
     */
    async validateOrder(isForceValidate) {
        const order = this.currentOrder;
        const acompteLines = (order.payment_ids || []).filter(
            (line) => line.payment_method_id && line.payment_method_id.is_acompte
        );
        if (acompteLines.length) {
            const partner = orderPartner(order);
            if (!partner) {
                this.dialog.add(AlertDialog, {
                    title: "Client obligatoire",
                    body: "Sélectionnez le client pour imputer son acompte.",
                });
                return;
            }
            let acomptes = null;
            try {
                acomptes = await this.pos.data.call(
                    "pos.acompte",
                    "get_partner_acomptes",
                    [partner.id, false]
                );
            } catch (error) {
                // Contrôle impossible (réseau, serveur, session multi-société) :
                // on ne bloque PAS la vente. `pos.payment._apply_acompte` refait
                // le contrôle à l'enregistrement et refuse tout dépassement —
                // c'est lui qui fait foi. Immobiliser la caisse sur une coupure
                // réseau, pour un contrôle redondant, coûte plus cher que de
                // laisser le serveur trancher.
                console.error("pos_acompte: contrôle du solde impossible", error);
                acomptes = null;
            }
            const residuals = {};
            for (const acompte of acomptes || []) {
                residuals[acompte.name] = acompte.residual;
            }
            for (const line of acompteLines) {
                if (!line.acompte_name) {
                    this.dialog.add(AlertDialog, {
                        title: "Acompte non identifié",
                        body:
                            "Supprimez la ligne « Acompte » et re-sélectionnez " +
                            "l'acompte à imputer.",
                    });
                    return;
                }
                if (acomptes === null || line.amount <= 0) {
                    continue;
                }
                const residual = residuals[line.acompte_name];
                // Absent de la liste : `get_partner_acomptes` ne renvoie que les
                // acomptes encore ouverts. Celui-ci a donc été soldé entre-temps,
                // sur une autre caisse ou sur une vente précédente.
                if (residual === undefined) {
                    this.dialog.add(AlertDialog, {
                        title: "Acompte déjà soldé",
                        body:
                            `L'acompte ${line.acompte_name} n'a plus de solde ` +
                            "disponible : il a été entièrement imputé ou " +
                            "remboursé. Supprimez la ligne « Acompte ».",
                    });
                    return;
                }
                // Tolérance alignée sur celle du serveur (`_apply_acompte` :
                // rounding / 2). Sans elle, un solde stocké à 2 024,9999 bloque
                // une imputation de 2 025 que le serveur accepterait.
                const tolerance = (this.pos.currency?.rounding || 0.01) / 2;
                if (line.amount > residual + tolerance) {
                    this.dialog.add(AlertDialog, {
                        title: "Solde d'acompte insuffisant",
                        body:
                            `L'acompte ${line.acompte_name} ne dispose que de ` +
                            `${this.env.utils.formatCurrency(residual)}, ` +
                            `or ${this.env.utils.formatCurrency(line.amount)} ` +
                            "sont imputés. Corrigez le montant.",
                    });
                    return;
                }
            }
        }
        return super.validateOrder(...arguments);
    },
});
