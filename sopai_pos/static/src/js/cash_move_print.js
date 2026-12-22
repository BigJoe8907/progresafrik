/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { parseFloat } from "@web/views/fields/parsers";
import { formatDateTime } from "@web/core/l10n/dates";
import { useService } from "@web/core/utils/hooks";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { CashMovePopup } from "@point_of_sale/app/components/popups/cash_move_popup/cash_move_popup";
import { CashMoveReceipt } from "@point_of_sale/app/components/popups/cash_move_popup/cash_move_receipt/cash_move_receipt";

const { DateTime } = luxon;

// Coupures FCFA (XOF), du plus grand au plus petit.
const SOPAI_DENOMS = [10000, 5000, 2000, 1000, 500, 250, 200, 100, 50, 25, 10, 5];

const SOPAI_TYPE_LABELS = {
    recette: "Recette du jour en espèce",
    fond: "Fond de caisse",
    autre: "Autre dépense",
};

// Le ticket cash in/out reçoit le type, le libellé de type et le billetage.
CashMoveReceipt.props = {
    ...CashMoveReceipt.props,
    type: { type: String, optional: true },
    typeLabel: { type: String, optional: true },
    billetage: { type: Array, optional: true },
};

patch(CashMovePopup.prototype, {
    setup() {
        super.setup(...arguments);
        this.dialog = useService("dialog");
        this.sopaiDenoms = SOPAI_DENOMS;
        this.state.billetage = {};        // { coupure: nombre }
        this.state.cashoutType = null;    // 'recette' | 'fond' | 'autre'
        this.state.amountLocked = false;
    },

    get sopaiBilletageTotal() {
        let total = 0;
        for (const denom of this.sopaiDenoms) {
            total += (parseInt(this.state.billetage[denom]) || 0) * denom;
        }
        return total;
    },

    sopaiSetCount(denom, ev) {
        const v = parseInt(ev.target.value);
        this.state.billetage[denom] = !v || v < 0 ? 0 : v;
    },

    async onSelectType(type) {
        this.state.cashoutType = type;
        this.state.billetage = {};
        if (type === "autre") {
            this.state.amountLocked = false;
            return;
        }
        // Recette / fond de caisse : montant automatique, verrouillé.
        const res = await this.pos.data.call(
            "pos.session",
            "sopai_cashout_amounts",
            [this.pos.session.id]
        );
        const amount = type === "recette" ? res.recette : res.fond;
        this.state.amount = String(amount || 0);
        this.state.amountLocked = true;
    },

    async confirm() {
        const type = this.state.type;

        // Montant : pour recette/fond on reprend la valeur AUTORITAIRE du
        // serveur (verrouillage réel, indépendant du champ à l'écran).
        let amount = parseFloat(this.state.amount);
        if (type === "out" && ["recette", "fond"].includes(this.state.cashoutType)) {
            const res = await this.pos.data.call(
                "pos.session",
                "sopai_cashout_amounts",
                [this.pos.session.id]
            );
            amount = this.state.cashoutType === "recette" ? res.recette : res.fond;
        }
        const formattedAmount = this.env.utils.formatCurrency(amount);

        if (!amount) {
            this.notification.add(_t("Cash in/out of %s is ignored.", formattedAmount));
            return this.props.close();
        }

        // Billetage obligatoire et égal au montant (entrée comme sortie).
        const billetageTotal = this.sopaiBilletageTotal;
        if (Math.abs(billetageTotal - amount) > 0.5) {
            this.dialog.add(AlertDialog, {
                title: _t("Billetage à corriger"),
                body: _t(
                    "Le total du billetage (%s) doit être égal au montant (%s). " +
                        "Saisissez le détail des coupures avant de valider.",
                    this.env.utils.formatCurrency(billetageTotal),
                    formattedAmount
                ),
            });
            return;
        }

        // Motif : préfixé par le type de sortie éventuel.
        let reason = (this.state.reason || "").trim();
        const typeLabel =
            type === "out" && this.state.cashoutType
                ? SOPAI_TYPE_LABELS[this.state.cashoutType]
                : "";
        if (typeLabel) {
            reason = reason ? `${typeLabel} - ${reason}` : typeLabel;
        }

        const translatedType = _t(type);
        const extras = { formattedAmount, translatedType };

        await this.pos.data.call(
            "pos.session",
            "try_cash_in_out",
            this._prepareTryCashInOutPayload(type, amount, reason, this.partnerId, extras),
            {},
            true
        );
        await this.pos.logEmployeeMessage(
            `${_t("Cash")} ${translatedType} - ${_t("Amount")}: ${formattedAmount}`,
            "CASH_DRAWER_ACTION"
        );

        // Lignes de billetage pour le ticket.
        const billetageLines = [];
        for (const denom of this.sopaiDenoms) {
            const count = parseInt(this.state.billetage[denom]) || 0;
            if (count > 0) {
                billetageLines.push({ denom, count, amount: denom * count });
            }
        }

        const order = this.pos.models["pos.order"].create({
            session_id: this.pos.session,
            company_id: this.pos.company,
            config_id: this.pos.config,
            user_id: this.pos.user,
            ticket_code: "",
            tracking_number: "",
            sequence_number: 0,
            pos_reference: "",
        });
        await this.printer.print(
            CashMoveReceipt,
            {
                reason,
                translatedType,
                type,
                typeLabel,
                billetage: billetageLines,
                order: order,
                formattedAmount,
                date: formatDateTime(DateTime.now()),
            },
            { webPrintFallback: true }
        );
        this.pos.models["pos.order"].delete(order);

        this.props.close();
        this.notification.add(
            _t("Successfully made a cash %s of %s.", type, formattedAmount),
            3000
        );
    },
});
