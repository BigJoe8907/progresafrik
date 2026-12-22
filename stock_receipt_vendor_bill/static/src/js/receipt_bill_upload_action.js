import { registry } from "@web/core/registry";
import { createBillFromFiles, pickInvoiceFiles } from "./upload_flow";

/**
 * Actions entry of the transfer list: turns the selected receipts into a single
 * draft vendor bill, with no dialog in between.
 *
 * Registered as a function rather than a component so nothing is rendered — the
 * only interaction is the browser file picker.
 */
async function uploadVendorInvoice(env, action) {
    const context = action.context || {};
    const pickingIds = context.active_ids || (context.active_id ? [context.active_id] : []);
    if (!pickingIds.length) {
        return;
    }
    // Opened first: awaiting anything before this can cost the user gesture the
    // browser requires to show the picker.
    const files = await pickInvoiceFiles();
    if (!files.length) {
        return;
    }
    await createBillFromFiles(env.services, pickingIds, files);
}

registry.category("actions").add("stock_receipt_vendor_bill.upload", uploadVendorInvoice);
