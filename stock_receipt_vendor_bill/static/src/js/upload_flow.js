/**
 * Shared plumbing for the "upload the invoice, get a draft bill" flow, used
 * both by the button on a receipt and by the Actions entry of the transfer list.
 */

export const INVOICE_ACCEPT = ".pdf,.png,.jpg,.jpeg,.webp,image/*,application/pdf";

/**
 * Read a file as base64 so it can travel through the ORM instead of an upload
 * route, whose payload shape changes between Odoo versions.
 */
export function readFileAsBase64(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () =>
            resolve({
                name: file.name,
                mimetype: file.type,
                // drop the "data:<mime>;base64," prefix
                data: String(reader.result).split(",")[1],
            });
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(file);
    });
}

/**
 * Open the file picker without a hosting component.
 *
 * Must be called before any await in the click handler: browsers only open the
 * picker while the user gesture is still active.
 */
export function pickInvoiceFiles() {
    return new Promise((resolve) => {
        const input = document.createElement("input");
        input.type = "file";
        input.accept = INVOICE_ACCEPT;
        input.multiple = true;
        input.style.display = "none";
        document.body.appendChild(input);
        const finish = (files) => {
            input.remove();
            resolve(files);
        };
        input.addEventListener("change", () => finish([...(input.files || [])]), { once: true });
        input.addEventListener("cancel", () => finish([]), { once: true });
        input.click();
    });
}

/** Send the chosen files to the server and open the draft bill it created. */
export async function createBillFromFiles(services, pickingIds, files) {
    const payload = await Promise.all(files.map(readFileAsBase64));
    const action = await services.orm.call(
        "stock.picking",
        "action_create_bill_from_files",
        [pickingIds, payload]
    );
    if (action) {
        await services.action.doAction(action);
    }
    return action;
}
