import { Component, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { _t } from "@web/core/l10n/translation";
import { createBillFromFiles, INVOICE_ACCEPT } from "./upload_flow";

/**
 * Header button on a receipt: opens the file picker, sends the chosen documents
 * to the server and lands on the draft vendor bill it created.
 */
export class ReceiptBillUploader extends Component {
    static template = "stock_receipt_vendor_bill.ReceiptBillUploader";
    static props = { ...standardWidgetProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ busy: false });
        this.fileInput = useRef("fileInput");
    }

    get accept() {
        return INVOICE_ACCEPT;
    }

    get isBillable() {
        return this.props.record.data.billing_state === "to_bill";
    }

    get label() {
        return _t("Upload Vendor Invoice");
    }

    onClick() {
        if (this.state.busy) {
            return;
        }
        // Reset so picking the same file twice still fires a change event.
        this.fileInput.el.value = "";
        this.fileInput.el.click();
    }

    async onFileChange(ev) {
        const files = [...(ev.target.files || [])];
        if (!files.length) {
            return;
        }
        this.state.busy = true;
        try {
            await createBillFromFiles(
                { orm: this.orm, action: this.action },
                [this.props.record.resId],
                files
            );
        } finally {
            this.state.busy = false;
        }
    }
}

export const receiptBillUploader = {
    component: ReceiptBillUploader,
    fieldDependencies: [{ name: "billing_state", type: "selection" }],
};

registry.category("view_widgets").add("receipt_bill_uploader", receiptBillUploader);
