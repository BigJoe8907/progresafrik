/** @odoo-module **/

import { Component } from "@odoo/owl";
import { ReceiptHeader } from "@point_of_sale/app/screens/receipt_screen/receipt/receipt_header/receipt_header";

/**
 * Reçu d'acompte : justificatif INTERNE, imprimé à l'encaissement d'un
 * acompte de commande. Ce n'est pas un reçu normalisé DGI — aucune commande
 * POS n'est créée à ce stade, la facture normalisée est émise au retrait de
 * la commande, pour son montant total.
 */
export class PosAcompteReceipt extends Component {
    static template = "pos_acompte.AcompteReceipt";
    static components = { ReceiptHeader };
    static props = {
        name: String,
        formattedAmount: String,
        partnerName: String,
        partnerPhone: { type: String, optional: true },
        methodName: String,
        note: { type: String, optional: true },
        datePickup: { type: String, optional: true },
        date: String,
        order: Object,
    };
}
