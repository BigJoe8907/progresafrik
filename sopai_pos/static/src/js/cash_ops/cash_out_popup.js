/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { formatDateTime } from "@web/core/l10n/dates";
import { Dialog } from "@web/core/dialog/dialog";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { useAsyncLockedMethod } from "@point_of_sale/app/hooks/hooks";
import {
    SopaiBilletageGrid,
    billetageTotal,
    billetageLines,
} from "@sopai_pos/js/cash_ops/billetage_grid";
import { SopaiCashOpReceipt } from "@sopai_pos/js/cash_ops/receipt";

const { DateTime } = luxon;

const OPERATIONS = {
    recette: {
        title: "Sortie recette",
        reason: "Recette du jour en espèce",
        receiptTitle: "BON DE SORTIE — RECETTE",
    },
    fond: {
        title: "Sortie fond de caisse",
        reason: "Fond de caisse",
        receiptTitle: "BON DE SORTIE — FOND DE CAISSE",
    },
};

/**
 * Sorties de caisse SOPAI (procédure CAI-002), à la clôture de la journée :
 *
 * - « Sortie recette » : décaissement de la recette espèces du jour. Le
 *   montant est calculé par le serveur et verrouillé ; le billetage saisi
 *   doit lui être strictement égal.
 * - « Sortie fond de caisse » : remise (totale ou PARTIELLE) du fonds à
 *   la réserve de monnaie. Le montant sorti est le total du billetage
 *   saisi par la caissière, plafonné au fonds d'ouverture (contrôle
 *   serveur). Les coupures souhaitées en échange doivent être d'un
 *   montant strictement égal : un bon de réapprovisionnement est créé
 *   et émis automatiquement dans le module Réserve de monnaie.
 */
export class SopaiCashOutPopup extends Component {
    static template = "sopai_pos.CashOutPopup";
    static components = { Dialog, SopaiBilletageGrid };
    static props = {
        operation: String, // 'recette' | 'fond'
        close: Function,
    };

    setup() {
        this.pos = usePos();
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.printer = useService("printer");
        this.op = OPERATIONS[this.props.operation];
        this.state = useState({
            amount: 0,
            billetage: {}, // espèces sorties { coupure: nombre }
            wanted: {},    // coupures souhaitées en échange (fond uniquement)
            fund: null,    // fonds de caisse rattaché au PDV (fond uniquement)
            observation: "",
        });
        this.confirm = useAsyncLockedMethod(this.confirm);
        onWillStart(async () => {
            const amounts = await this.pos.data.call(
                "pos.session",
                "sopai_cashout_amounts",
                [this.pos.session.id]
            );
            this.state.amount =
                this.props.operation === "recette" ? amounts.recette : amounts.fond;
            if (this.props.operation === "fond") {
                try {
                    this.state.fund = await this.pos.data.call(
                        "pos.session",
                        "sopai_fund_for_config",
                        [this.pos.session.id]
                    );
                } catch (error) {
                    // Ne pas casser l'ouverture du popup : la vérification de
                    // this.state.fund dans confirm() bloquera la validation.
                    console.error("sopai_fund_for_config:", error);
                    this.state.fund = null;
                }
            }
        });
    }

    get isFond() {
        return this.props.operation === "fond";
    }

    get billetageTotal() {
        return billetageTotal(this.state.billetage);
    }

    get wantedTotal() {
        return billetageTotal(this.state.wanted);
    }

    _alert(title, body) {
        this.dialog.add(AlertDialog, { title, body });
    }

    async confirm() {
        // Montant AUTORITAIRE du serveur, re-lu à la validation.
        const amounts = await this.pos.data.call(
            "pos.session",
            "sopai_cashout_amounts",
            [this.pos.session.id]
        );
        const maxAmount = this.isFond ? amounts.fond : amounts.recette;
        this.state.amount = maxAmount;

        if (!maxAmount) {
            this._alert(
                this.op.title,
                this.isFond
                    ? "Aucun fonds de caisse d'ouverture à sortir."
                    : "Aucune recette en espèces à sortir sur cette session."
            );
            return;
        }

        let amount;
        if (this.isFond) {
            // Sortie partielle autorisée : le montant sorti est le total
            // du billetage, plafonné au fonds d'ouverture.
            amount = this.billetageTotal;
            if (amount <= 0) {
                this._alert(
                    "Billetage obligatoire",
                    "Saisissez le billetage des espèces à sortir : le " +
                        "montant sorti est le total du billetage."
                );
                return;
            }
            if (amount > maxAmount + 0.5) {
                this._alert(
                    "Montant trop élevé",
                    `Le total du billetage (${this.env.utils.formatCurrency(amount)}) ` +
                        `dépasse le fonds de caisse d'ouverture ` +
                        `(${this.env.utils.formatCurrency(maxAmount)}).`
                );
                return;
            }
        } else {
            // Recette : montant verrouillé, billetage strictement égal.
            amount = maxAmount;
            if (Math.abs(this.billetageTotal - amount) > 0.5) {
                this._alert(
                    "Billetage à corriger",
                    `Le total du billetage (${this.env.utils.formatCurrency(this.billetageTotal)}) ` +
                        `doit être égal au montant à sortir ` +
                        `(${this.env.utils.formatCurrency(amount)}).`
                );
                return;
            }
        }
        const formattedAmount = this.env.utils.formatCurrency(amount);

        let bonInfo = null;
        if (this.isFond) {
            if (!this.state.fund) {
                this._alert(
                    "Fonds de caisse introuvable",
                    "Aucun fonds de caisse n'est rattaché à ce point de vente " +
                        "dans le module Réserve de monnaie. La demande " +
                        "d'approvisionnement ne peut pas être créée."
                );
                return;
            }
            if (Math.abs(this.wantedTotal - amount) > 0.5) {
                this._alert(
                    "Coupures souhaitées à corriger",
                    `Le total des coupures souhaitées (${this.env.utils.formatCurrency(this.wantedTotal)}) ` +
                        `doit être égal au montant remis (${formattedAmount}) : ` +
                        "c'est un échange, le montant ne change pas."
                );
                return;
            }
            // Demande d'approvisionnement : espèces remises = billetage
            // sorti, espèces demandées = coupures souhaitées.
            let bonError = null;
            try {
                bonInfo = await this.pos.data.call(
                    "pos.session",
                    "sopai_create_fund_bon",
                    [this.pos.session.id, this.state.billetage, this.state.wanted]
                );
            } catch (error) {
                bonInfo = null;
                bonError = error?.data?.message || error?.message || null;
            }
            if (!bonInfo) {
                this._alert(
                    "Demande d'approvisionnement impossible",
                    (bonError ||
                        "Aucun fonds de caisse n'est rattaché à ce point de vente.") +
                        " La sortie de caisse est annulée : contactez le " +
                        "responsable de la réserve de monnaie."
                );
                return;
            }
        }

        let reason = this.op.reason;
        if (bonInfo && bonInfo.name) {
            reason += ` - Bon ${bonInfo.name}`;
        }
        const observation = (this.state.observation || "").trim();
        if (observation) {
            reason += ` - ${observation}`;
        }

        const translatedType = _t("out");
        // `sopaiOperation` est relu côté serveur : la sortie de fond de
        // caisse est comptabilisée face au compte dédié du point de vente
        // (donc sans rapprochement), la sortie de recette reste native.
        const extras = {
            formattedAmount,
            translatedType,
            sopaiOperation: this.props.operation,
        };
        await this.pos.data.call(
            "pos.session",
            "try_cash_in_out",
            [[this.pos.session.id], "out", amount, reason,
             this.pos.user.partner_id.id, extras],
            {},
            true
        );
        await this.pos.logEmployeeMessage(
            `${_t("Cash")} ${translatedType} - ${_t("Amount")}: ${formattedAmount}`,
            "CASH_DRAWER_ACTION"
        );

        // Justificatif imprimé.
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
            SopaiCashOpReceipt,
            {
                title: this.op.receiptTitle,
                reason,
                formattedAmount,
                date: formatDateTime(DateTime.now()),
                order,
                billetage: billetageLines(this.state.billetage),
                wanted: this.isFond ? billetageLines(this.state.wanted) : [],
                bonName: bonInfo && bonInfo.name ? bonInfo.name : "",
            },
            { webPrintFallback: true }
        );
        this.pos.models["pos.order"].delete(order);

        this.props.close();
        this.notification.add(
            `${this.op.title} : ${formattedAmount} décaissé(s).`,
            3000
        );
    }

    cancel() {
        this.props.close();
    }
}
