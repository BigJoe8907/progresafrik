/** @odoo-module **/

import { ReceiptScreen } from "@point_of_sale/app/screens/receipt_screen/receipt_screen";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { onMounted } from "@odoo/owl";

patch(ReceiptScreen.prototype, {
    setup() {
        super.setup();
        this.config = this.pos.config;
        this.orm = useService("orm");
        this.notification = this.env.services.notification;
        console.log("ReceiptScreen setup - print_a4:", this.config.print_a4);

        // Charger jsPDF et html2canvas
        const loadScript = (src) => {
            return new Promise((resolve, reject) => {
                const script = document.createElement("script");
                script.src = src;
                script.onload = resolve;
                script.onerror = reject;
                document.head.appendChild(script);
            });
        };

        // Charger les scripts de manière asynchrone
        onMounted(async () => {
            if (this.config.print_a4) {
                try {
                    await Promise.all([
                        loadScript("https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/jspdf.umd.min.js"),
                        loadScript("https://cdnjs.cloudflare.com/ajax/libs/html2canvas/1.4.1/html2canvas.min.js"),
                    ]);
                    console.log("jsPDF et html2canvas chargés avec succès");
                } catch (error) {
                    console.error("Échec du chargement de jsPDF ou html2canvas :", error);
                    this.notification.add(
                        "Erreur lors du chargement des bibliothèques PDF",
                        { type: "danger", sticky: false }
                    );
                    return;
                }

                // Ajouter le bouton à côté de "Paiement Réussi"
                const paymentSuccessContainer = document.querySelector(".o_payment_successful .d-flex.align-items-center");
                if (paymentSuccessContainer) {
                    const button = document.createElement("button");
                    button.className = "button print btn btn-lg btn-secondary py-3 ms-3";
                    button.style.cssText = "display: inline-block !important; visibility: visible !important; z-index: 1000;";
                    button.innerHTML = '<i class="fa fa-file-pdf-o ms-2"></i> Imprimer Reçu A4';
                    button.addEventListener("click", () => this.printA4Receipt());
                    paymentSuccessContainer.appendChild(button);
                    console.log("Bouton d'impression A4 ajouté à côté de Paiement Réussi");
                    console.log("HTML du bouton :", button.outerHTML);
                } else {
                    console.error("Aucun élément .o_payment_successful .d-flex.align-items-center trouvé");
                    // Fallback : ajouter à .receipt-screen
                    const receiptScreen = document.querySelector(".receipt-screen");
                    if (receiptScreen) {
                        const button = document.createElement("button");
                        button.className = "button print btn btn-lg btn-secondary py-3";
                        button.style.cssText = "display: block !important; visibility: visible !important; z-index: 1000; margin: 10px;";
                        button.innerHTML = '<i class="fa fa-file-pdf-o ms-2"></i> Imprimer Reçu A4';
                        button.addEventListener("click", () => this.printA4Receipt());
                        receiptScreen.appendChild(button);
                        console.log("Bouton d'impression A4 ajouté à .receipt-screen en fallback");
                    } else {
                        console.error("Aucun élément .receipt-screen trouvé pour le fallback");
                    }
                }
            }
        });
    },

    async printA4Receipt() {
        console.log("printA4Receipt appelé - print_a4:", this.config.print_a4);
        if (!this.config.print_a4) {
            console.log("print_a4 est faux, le bouton ne devrait pas être visible");
            return;
        }
        try {
            const order = this.currentOrder;
            if (!order) {
                console.error("Aucune commande sélectionnée pour l'impression");
                this.notification.add(
                    "Aucune commande sélectionnée pour l'impression",
                    { type: "danger", sticky: false }
                );
                return;
            }
            // Vérifier si l'ordre est synchronisé
            if (!order.id) {
                console.log("Commande non synchronisée, envoi au serveur...");
                await this.pos.push_single_order(order);
            }
            console.log("ID de la commande :", order.id);
            // Recharger les données de l'ordre
            let orderData = {};
            if (order.id) {
                orderData = await this.orm.call("pos.order", "read", [
                    [order.id],
                    ["name", "amount_total", "company_id", "is_normalized", "qr_code_image", "secu_codemecefdgi", "secu_nim", "secu_counters", "secu_datetime"]
                ]);
                console.log("Données de la commande serveur :", orderData[0]);
            }
            // Charger les lignes
            const lines = order.get_orderlines ? order.get_orderlines() : [];
            let serverLines = [];
            if (order.id) {
                serverLines = await this.orm.call("pos.order.line", "search_read", [
                    [["order_id", "=", order.id]],
                    ["product_id", "qty", "price_unit", "discount", "price_subtotal_incl"]
                ]);
            }
            console.log("Lignes de la commande serveur :", serverLines);
            console.log("Données de la commande :", {
                name: orderData[0]?.name || order.name,
                amount_total: orderData[0]?.amount_total || order.amount_total,
                company_id: orderData[0]?.company_id || order.company_id,
                is_normalized: orderData[0]?.is_normalized || order.is_normalized,
                qr_code_image: orderData[0]?.qr_code_image || order.qr_code_image,
                secu_codemecefdgi: orderData[0]?.secu_codemecefdgi || order.secu_codemecefdgi,
                secu_nim: orderData[0]?.secu_nim || order.secu_nim,
                secu_counters: orderData[0]?.secu_counters || order.secu_counters,
                secu_datetime: orderData[0]?.secu_datetime || order.secu_datetime,
                lines: lines.length > 0 ? lines.map(line => ({
                    product_id: line.product_id?.name || line.name,
                    qty: line.quantity || line.qty,
                    price_unit: line.price_unit,
                    discount: line.discount,
                    price_subtotal_incl: line.price_subtotal_incl,
                })) : serverLines.map(line => ({
                    product_id: line.product_id[1],
                    qty: line.qty,
                    price_unit: line.price_unit,
                    discount: line.discount,
                    price_subtotal_incl: line.price_subtotal_incl,
                })),
            });
            if (!order.id) {
                console.error("L'ID de la commande est toujours indéfini après la synchronisation");
                this.notification.add(
                    "Impossible de synchroniser la commande pour l'impression",
                    { type: "danger", sticky: false }
                );
                return;
            }
            // Vérifier si jsPDF et html2canvas sont disponibles
            if (!window.jspdf || !window.html2canvas) {
                console.error("jsPDF ou html2canvas non chargés");
                this.notification.add(
                    "Bibliothèques PDF non chargées",
                    { type: "danger", sticky: false }
                );
                return;
            }
            // Récupérer le HTML du rapport
            const reportUrl = `/report/html/pos_mecef_a4_receipt.report_pos_a4_receipt_document/${order.id}`;
            const response = await fetch(reportUrl);
            if (!response.ok) {
                throw new Error(`Échec de la récupération du rapport : ${response.statusText}`);
            }
            const htmlContent = await response.text();

            // Créer un élément temporaire pour le HTML
            const tempDiv = document.createElement('div');
            tempDiv.style.width = '210mm';
            tempDiv.style.height = '297mm';
            tempDiv.style.padding = '10mm';
            tempDiv.style.boxSizing = 'border-box';
            tempDiv.style.background = '#fff';
            tempDiv.innerHTML = htmlContent;
            document.body.appendChild(tempDiv);

            // Générer le PDF avec jsPDF et html2canvas
            const { jsPDF } = window.jspdf;
            const canvas = await window.html2canvas(tempDiv, {
                scale: 2,
                width: 210 * 3.78, // 210mm * 3.78 pixels/mm (à 96 DPI)
                height: 297 * 3.78, // 297mm * 3.78 pixels/mm
                windowWidth: 210 * 3.78,
                windowHeight: 297 * 3.78
            });
            const imgData = canvas.toDataURL('image/png');
            const pdf = new jsPDF({
                orientation: 'portrait',
                unit: 'mm',
                format: 'a4'
            });
            const pdfWidth = 210; // Largeur A4 en mm
            const pdfHeight = (canvas.height * pdfWidth) / canvas.width;
            pdf.addImage(imgData, 'PNG', 0, 0, pdfWidth, pdfHeight);
            pdf.save(`reçu_${order.id}.pdf`);

            // Nettoyer
            document.body.removeChild(tempDiv);
            this.currentOrder._printed = true;
        } catch (error) {
            console.error("Erreur d'impression A4 :", error);
            this.notification.add(
                "Erreur lors de la génération du reçu A4 : " + (error.message || "Erreur inconnue"),
                { type: "danger", sticky: false }
            );
        }
    },
});