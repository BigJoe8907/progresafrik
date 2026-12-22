/** @odoo-module */
import { ProductCard } from "@point_of_sale/app/components/product_card/product_card";
import { patch } from "@web/core/utils/patch";


patch(ProductCard, {
    props: {
        ...ProductCard.props,
        stockQuantity: { type: Number, optional: true },
    },
});
