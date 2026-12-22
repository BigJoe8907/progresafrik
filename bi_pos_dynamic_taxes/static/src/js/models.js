/** @odoo-module */


import { PosOrderline } from "@point_of_sale/app/models/pos_order_line";
import { Orderline } from "@point_of_sale/app/components/orderline/orderline";
import { accountTaxHelpers } from "@account/helpers/account_tax";
import { floatIsZero, roundPrecision } from "@web/core/utils/numbers";
import { parseUTCString, qrCodeSrc, random5Chars, uuidv4, gte, lt } from "@point_of_sale/utils";

import { patch } from "@web/core/utils/patch";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { markRaw, reactive } from "@odoo/owl";
import { PosOrder } from "@point_of_sale/app/models/pos_order";

patch(Orderline, {
    props: {
        ...Orderline.props,
        line: {
            ...Orderline.props.line,
            all_tax: { type: Number, optional: true },
            tax_string: { type: String, optional: true },
            tax_id_include_base: { type: String, optional: true },
            
        },
    },
});

patch(PosOrderline.prototype, {
    setup() {
        super.setup(...arguments);
        this.all_tax = this.all_tax || 0.0;
        this.tax_string = this.tax_string || '';
        this.tax_id_include_base = this.tax_id_include_base || "";
    },

    prepareBaseLineForTaxesComputationExtraValues(customValues = {}) {
        const order = this.order_id;
        const currency = order.config.currency_id;
        const extraValues = { currency_id: currency };
        const product = this.getProduct();
        const priceUnit = this.price_unit;
        const discount = this.getDiscount();
        let taxes;

        if (this.config.modify_taxes_line && !this.get_tax_id_include_base() == ""){
            let tax_data = JSON.parse(this.get_tax_id_include_base())

            let final_tax_data = []
            for (var bi_tax of this.config.taxes_ids){
                for (var tax of tax_data){
                    if (tax == bi_tax.id){
                        final_tax_data.push(bi_tax)
                    }
                }
            }
            taxes = final_tax_data;
        }else{
            taxes = this.tax_ids;
        }
        const values = {
            ...extraValues,
            quantity: this.qty,
            price_unit: priceUnit,
            discount: discount,
            tax_ids: taxes,
            product_id: this.product_id,
            ...customValues,
        };
        if (order.fiscal_position_id) {
            values.tax_ids = order.fiscal_position_id.getTaxesAfterFiscalPosition(
                values.tax_ids,
                order.fiscal_position_id,
                order.models
            );
        }
        return values;
    },

    
    set_all_tax(all_tax) {
        this.all_tax = all_tax;
    },
    get_all_tax() {
        return this.all_tax;
    },
    set_tax_string(tax_string) {
        this.tax_string = tax_string;
    },
    get_tax_string() {
        return this.tax_string;
    },
    set_tax_id_include_base(tax_id_include_base) {
        this.tax_id_include_base = tax_id_include_base;
    },
    get_tax_id_include_base() {
        return this.tax_id_include_base;
    },

    get_all_prices(qty = this.get_quantity()) {
        const product = this.get_product();
        const priceUnit = this.get_unit_price();
        const discount = this.get_discount();
        const priceUnitAfterDiscount = priceUnit * (1.0 - discount / 100.0);
        let taxes =this.tax_ids || product.taxes_id;
        if (this.config.modify_taxes_line && !this.get_tax_id_include_base() == ""){
            let tax_data = JSON.parse(this.get_tax_id_include_base())

            let final_tax_data = []
            for (var bi_tax of this.config.taxes_ids){
                for (var tax of tax_data){
                    if (tax == bi_tax.id){
                        final_tax_data.push(bi_tax)
                    }
                }
            }
            taxes = final_tax_data;
        }else{
            taxes = this.tax_ids || product.taxes_id;
        }

        // Fiscal position.
        const fiscalPosition = this.order_id.fiscal_position_id;
        if (fiscalPosition) {
            taxes = getTaxesAfterFiscalPosition(taxes, fiscalPosition, this.models);
        }

        const taxesData = getTaxesValues(
            taxes,
            priceUnitAfterDiscount,
            qty,
            product,
            this.config._product_default_values,
            this.company,
            this.currency
        );
        const taxesDataBeforeDiscount = getTaxesValues(
            taxes,
            priceUnit,
            qty,
            product,
            this.config._product_default_values,
            this.company,
            this.currency
        );

        // Tax details.
        const taxDetails = {};
        for (const taxData of taxesData.taxes_data) {
            taxDetails[taxData.id] = {
                amount: taxData.tax_amount,
                base: taxData.base,
            };
        }

        return {
            priceWithTax: taxesData.total_included,
            priceWithoutTax: taxesData.total_excluded,
            priceWithTaxBeforeDiscount: taxesDataBeforeDiscount.total_included,
            priceWithoutTaxBeforeDiscount: taxesDataBeforeDiscount.total_excluded,
            tax: taxesData.total_included - taxesData.total_excluded,
            taxDetails: taxDetails,
            taxesData: taxesData.taxes_data,
        };
    },


    
    get priceIncl() {
        let tax_charge = this.all_tax
        if(tax_charge){
            let total = this.currency.round(this.prices.total_excluded * this.order_id.orderSign);
            if(tax_charge){
                total += tax_charge;
            }
            return total;
        }
        else{
            return super.priceIncl;
        }          
    },
});

patch(PosOrder.prototype, {

    // get priceIncl() {
    //     let total = super.priceIncl;
    //     let tax_charge = this.all_tax
    //     console.log("tax_charge==========",tax_charge)
    //     if(tax_charge){
    //         total += tax_charge;
    //     }
    //     console.log("total==========",total)
    //     return total;
    // },

    
    // get taxTotals() {
    //     const currency = this.config.currency_id;
    //     const company = this.company;
    //     const extraValues = { currency_id: currency };
    //     const orderLines = this.lines;
    //     const isRefund = this._isRefundOrder();
    //     const documentSign = isRefund ? -1 : 1;

    //     const baseLines = [];
    //     for (const line of orderLines) {
    //         let taxes = line.tax_ids;

    //         if (this.config.modify_taxes_line && !line.get_tax_id_include_base() == ""){
    //             let tax_data = JSON.parse(line.get_tax_id_include_base())

    //             let final_tax_data = []
    //             for (var bi_tax of this.config.taxes_ids){
    //                 for (var tax of tax_data){
    //                     if (tax == bi_tax.id){
    //                         final_tax_data.push(bi_tax)
    //                     }
    //                 }
    //             }
    //             taxes = final_tax_data;
    //         }else{
    //             taxes = line.tax_ids;
    //         }
    //         if (this.fiscal_position_id) {
    //             taxes = this.fiscal_position_id.getTaxesAfterFiscalPosition(taxes, this.fiscal_position_id, this.models);
    //         }
    //         baseLines.push(
    //             accountTaxHelpers.prepare_base_line_for_taxes_computation(line, {
    //                 ...extraValues,
    //                 quantity: documentSign * line.qty,
    //                 tax_ids: taxes,
    //             })
    //         );
    //     }
    //     accountTaxHelpers.add_tax_details_in_base_lines(baseLines, company);
    //     accountTaxHelpers.round_base_lines_tax_details(baseLines, company);

    //     // For the generic 'get_tax_totals_summary', we only support the cash rounding that round the whole document.
    //     let cashRounding =
    //         !this.config.only_round_cash_method && this.config.cash_rounding
    //             ? this.config.rounding_method
    //             : null;

    //     const taxTotals = accountTaxHelpers.get_tax_totals_summary(baseLines, currency, company, {
    //         cash_rounding: cashRounding,
    //     });

    //     cashRounding = this.config.rounding_method;
    //     taxTotals.order_sign = documentSign;
    //     taxTotals.order_total =
    //         taxTotals.total_amount_currency - (taxTotals.cash_rounding_base_amount_currency || 0.0);
    //     taxTotals.order_rounding = taxTotals.cash_rounding_base_amount_currency || 0.0;
    //     taxTotals.order_to_pay = taxTotals.total_amount_currency;

    //     // Compute the amount left to pay (exclude the payment line for change).
    //     let amountPaid = 0.0;
    //     for (const payment of this.payment_ids) {
    //         if (payment.is_done() && !payment.is_change) {
    //             amountPaid += documentSign * payment.get_amount();
    //         }
    //     }

    //     // Compute the cash rounding amounts.
    //     // Basically, we have to determine if the residual amount if due to a cash rounding or not.
    //     let amountLeft = taxTotals.total_amount_currency - amountPaid;
    //     if (
    //         this.config.cash_rounding &&
    //         cashRounding &&
    //         this.payment_ids.some((x) => x.payment_method_id.is_cash_count)
    //     ) {
    //         if (!floatIsZero(amountLeft, this.currency.decimal_places)) {
    //             const roundingMethod = cashRounding.rounding_method;
    //             let lowerBound = 0.0;
    //             let upperBound = 0.0;
    //             if (roundingMethod === "UP") {
    //                 // Paid 15.70. It can be a cash rounding if in [15.66, 15.70].
    //                 lowerBound = -cashRounding.rounding + this.currency.rounding;
    //             } else if (roundingMethod === "DOWN") {
    //                 // Paid 15.70. It can be a cash rounding if in [15.70, 15.74].
    //                 upperBound = cashRounding.rounding - this.currency.rounding;
    //             } else if (roundingMethod === "HALF-UP") {
    //                 // Paid 15.70. It can be a cash rounding if in [15.66, 15.74].
    //                 const halfUpDelta =
    //                     this.currency.rounding *
    //                     Math.ceil(cashRounding.rounding / this.currency.rounding / 2);
    //                 lowerBound = -halfUpDelta;
    //                 upperBound = halfUpDelta;
    //             }
    //             const amountLeftWithRounding = amountLeft - taxTotals.order_rounding;
    //             if (
    //                 (lowerBound < amountLeftWithRounding && amountLeftWithRounding < upperBound) ||
    //                 floatIsZero(
    //                     lowerBound - amountLeftWithRounding,
    //                     this.currency.decimal_places
    //                 ) ||
    //                 floatIsZero(upperBound - amountLeftWithRounding, this.currency.decimal_places)
    //             ) {
    //                 taxTotals.payment_cash_rounding_amount_currency = -amountLeft;
    //                 taxTotals.order_rounding -= amountLeft;
    //                 taxTotals.order_to_pay -= amountLeft;
    //                 amountLeft = 0.0;
    //             }
    //         }
    //     }

    //     if (!floatIsZero(Math.min(0, amountLeft), this.currency.decimal_places)) {
    //         taxTotals.order_change = -amountLeft;
    //     }

    //     if (floatIsZero(taxTotals.order_rounding, this.currency.decimal_places)) {
    //         delete taxTotals.order_rounding;
    //     }
        
    //     return taxTotals;
    // }

});