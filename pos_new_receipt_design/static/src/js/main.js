import { OrderReceipt } from "@point_of_sale/app/screens/receipt_screen/receipt/order_receipt";
import { patch } from "@web/core/utils/patch"
import { Component, xml} from "@odoo/owl";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { generateQRCodeDataUrl } from "@point_of_sale/utils";
import { _t } from "@web/core/l10n/translation";
import { localization } from "@web/core/l10n/localization";
const { DateTime } = luxon;
import { formatCurrency as webFormatCurrency } from "@web/core/currency";

patch(PosStore.prototype, {
    async setup() {
        await super.setup(...arguments);
        if (this.config.enable_multi_receipt && this.config.receipt_design_id) {
            OrderReceipt.template = "pos_new_receipt_design.MultiOrderReceipt";
        }
        console.log("OrderReceipt.template: ", OrderReceipt.template);
    },
    getQrCode(order) {
        const baseUrl = order.config._base_url;
        const url = `${baseUrl}/pos/ticket/validate?access_token=${order.access_token}`;
        return generateQRCodeDataUrl(url);
    },
    vatText(order) {
        if (order.company.country_id?.vat_label) {
            return _t("%(vatLabel)s: %(vatId)s", {
                vatLabel: order.company.country_id.vat_label,
                vatId: order.company.vat,
            });
        }
        return _t("Tax ID: %(vatId)s", { vatId: this.order.company.vat });
    },

    tableName(order) {
        const table = order.table_id || order.self_ordering_table_id;
        if (table && order.customer_count) {
            return _t("Table %(number)s, Guests: %(count)s", {
                number: table.table_number,
                count: order.customer_count,
            });
        }
        if (table) {
            return _t("Table %(number)s", { number: table.table_number });
        }
        return "";
    },
    getReceiptDate(order) {
        const dt = DateTime.fromISO(order.date_order);
        return dt.toFormat("dd/MM/yyyy HH:mm");
    },
})

patch(OrderReceipt.prototype,{
    setup(){
        super.setup();
        this.pos = usePos();
    },

    get templateComponent() {
        var self = this;
        return class extends Component {
            setup() {
                super.setup();
            }
            static template = xml`${self.pos.config.receipt_design_id.design_receipt}`
        };
    },
});
