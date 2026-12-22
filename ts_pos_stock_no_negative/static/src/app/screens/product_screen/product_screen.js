import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { patch } from "@web/core/utils/patch";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";

patch(ProductScreen.prototype, {

    async addProductToOrder(args) {
        const is_restrict_negative = this?.pos?.config?.is_restrict_negative
        const quantityByProductTmplId = this?.state?.quantityByProductTmplId
        console.log(">>>>> ", this, args)
        const quantityAddedByproduct = quantityByProductTmplId[args.id]
        const is_storable = args?.is_storable
        if (is_restrict_negative && is_storable && (args?.qty_available <= 0 || quantityAddedByproduct >= args?.qty_available)){
            this.dialog.add(AlertDialog, {
                    title: _t("Insufficient Stock"),
                    body: _t(`Stock limit reached for ${args?.name}. Available quantity: ${args?.qty_available}.`),
                });
        }
        else{
            return await super.addProductToOrder(args)
        }
    },
    
});
