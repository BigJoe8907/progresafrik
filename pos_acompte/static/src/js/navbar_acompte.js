/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { Navbar } from "@point_of_sale/app/components/navbar/navbar";
import { PosAcomptePopup } from "@pos_acompte/js/acompte_popup";
import { PosAcompteRecapPopup } from "@pos_acompte/js/acompte_recap";

// Entrée « Acompte client » dans le menu de la caisse : encaissement d'un
// acompte de commande, sans création de commande POS (donc sans reçu
// normalisé).
patch(Navbar.prototype, {
    openAcomptePopup() {
        this.dialog.add(PosAcomptePopup);
    },

    // Les acomptes hors espèces n'apparaissent dans aucun total de session :
    // cet écran les rend consultables en cours de journée.
    openAcompteRecapPopup() {
        this.dialog.add(PosAcompteRecapPopup);
    },
});
