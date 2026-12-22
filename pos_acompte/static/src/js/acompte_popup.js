/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { formatDateTime } from "@web/core/l10n/dates";
import { Dialog } from "@web/core/dialog/dialog";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { useAsyncLockedMethod } from "@point_of_sale/app/hooks/hooks";
import { PosAcompteReceipt } from "@pos_acompte/js/acompte_receipt";

const { DateTime } = luxon;

/**
 * Encaissement d'un acompte de commande.
 *
 * Aucune commande POS n'est créée : la normalisation DGI est déclenchée par
 * toute `pos.order` payée, or la vente n'a pas encore eu lieu. Le serveur crée
 * l'acompte, l'entrée de caisse (pour l'espèces) et l'écriture d'avance
 * client ; la caisse imprime un reçu interne à présenter au retrait.
 */
export class PosAcomptePopup extends Component {
    static template = "pos_acompte.AcomptePopup";
    static components = { Dialog };
    static props = { close: Function };

    setup() {
        this.pos = usePos();
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.printer = useService("printer");
        const partner = this.currentPartner;
        const methods = this.depositMethods;
        this.state = useState({
            partnerId: partner ? partner.id : null,
            partnerName: partner ? partner.name : "",
            partnerPhone: partner ? partner.phone || partner.mobile || "" : "",
            search: "",
            results: [],
            searching: false,
            amount: "",
            methodId: methods.length ? methods[0].id : null,
            note: "",
            pickup: "",
        });
        this.confirm = useAsyncLockedMethod(this.confirm);
    }

    get currentPartner() {
        const order = this.pos.getOrder ? this.pos.getOrder() : null;
        if (!order) {
            return null;
        }
        return (order.getPartner ? order.getPartner() : order.partner_id) || null;
    }

    /** Modes de paiement du point de vente, hors imputation d'acompte. */
    get depositMethods() {
        return (this.pos.config.payment_method_ids || []).filter(
            (method) => !method.is_acompte
        );
    }

    get amountNumber() {
        return parseFloat(String(this.state.amount).replace(",", ".")) || 0;
    }

    _alert(title, body) {
        this.dialog.add(AlertDialog, { title, body });
    }

    async searchPartner() {
        const term = (this.state.search || "").trim();
        if (term.length < 2) {
            this.state.results = [];
            return;
        }
        this.state.searching = true;
        try {
            this.state.results = await this.pos.data.call(
                "res.partner",
                "search_read",
                [
                    ["|", "|",
                     ["name", "ilike", term],
                     ["phone", "ilike", term],
                     ["mobile", "ilike", term]],
                    ["id", "name", "phone", "mobile"],
                ],
                { limit: 15 }
            );
        } catch (error) {
            console.error("pos_acompte: recherche client", error);
            this.state.results = [];
        } finally {
            this.state.searching = false;
        }
    }

    onSearchKeyup(ev) {
        if (ev.key === "Enter") {
            this.searchPartner();
        }
    }

    selectPartner(partner) {
        this.state.partnerId = partner.id;
        this.state.partnerName = partner.name;
        this.state.partnerPhone = partner.phone || partner.mobile || "";
        this.state.results = [];
        this.state.search = "";
    }

    clearPartner() {
        this.state.partnerId = null;
        this.state.partnerName = "";
        this.state.partnerPhone = "";
    }

    async confirm() {
        const amount = this.amountNumber;
        if (!this.state.partnerId) {
            this._alert(
                "Client obligatoire",
                "Un acompte est nominatif : recherchez le client (ou créez-le " +
                    "depuis l'écran client de la caisse) avant d'encaisser."
            );
            return;
        }
        if (amount <= 0) {
            this._alert("Montant obligatoire", "Saisissez le montant de l'acompte versé.");
            return;
        }
        if (!this.state.methodId) {
            this._alert(
                "Mode de paiement obligatoire",
                "Indiquez comment le client a versé l'acompte."
            );
            return;
        }
        let data;
        try {
            data = await this.pos.data.call("pos.acompte", "create_from_pos", [
                {
                    session_id: this.pos.session.id,
                    partner_id: this.state.partnerId,
                    amount: amount,
                    payment_method_id: this.state.methodId,
                    note: this.state.note || "",
                    date_pickup: this.state.pickup || false,
                },
            ]);
        } catch (error) {
            this._alert(
                "Acompte non enregistré",
                error?.data?.message ||
                    error?.message ||
                    "Le serveur a refusé l'enregistrement de l'acompte. " +
                        "Aucun montant n'a été encaissé."
            );
            return;
        }

        const formattedAmount = this.env.utils.formatCurrency(data.amount);
        // Reçu interne : le composant d'en-tête a besoin d'une commande, on en
        // crée une temporaire en mémoire (jamais envoyée au serveur).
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
        try {
            await this.printer.print(
                PosAcompteReceipt,
                {
                    name: data.name,
                    formattedAmount,
                    partnerName: data.partner_name,
                    partnerPhone: data.partner_phone || "",
                    methodName: data.payment_method,
                    note: data.note || "",
                    datePickup: data.date_pickup || "",
                    date: formatDateTime(DateTime.now()),
                    order,
                },
                { webPrintFallback: true }
            );
        } finally {
            this.pos.models["pos.order"].delete(order);
        }

        this.props.close();
        this.notification.add(
            `Acompte ${data.name} : ${formattedAmount} encaissé(s) pour ${data.partner_name}.`,
            4000
        );
    }

    cancel() {
        this.props.close();
    }
}
