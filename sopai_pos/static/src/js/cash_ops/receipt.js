/** @odoo-module **/

import { Component } from "@odoo/owl";
import { ReceiptHeader } from "@point_of_sale/app/screens/receipt_screen/receipt/receipt_header/receipt_header";

/**
 * Bon de sortie / d'entrée de caisse SOPAI : justificatif imprimé des
 * opérations de caisse (recette, fond de caisse), avec billetage,
 * coupures souhaitées et référence du bon de réapprovisionnement.
 */
export class SopaiCashOpReceipt extends Component {
    static template = "sopai_pos.CashOpReceipt";
    static components = { ReceiptHeader };
    static props = {
        title: String,
        reason: String,
        formattedAmount: String,
        date: String,
        order: Object,
        billetage: { type: Array, optional: true },
        wanted: { type: Array, optional: true },
        bonName: { type: String, optional: true },
    };
}
