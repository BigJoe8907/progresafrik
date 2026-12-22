  /** @odoo-module **/

  import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
  import { PaymentScreenPaymentLines } from "@point_of_sale/app/screens/payment_screen/payment_lines/payment_lines";
  import { TwoTextInputPopup } from "../popup/two_input_popup";
  import { patch } from "@web/core/utils/patch";
  import { useService } from "@web/core/utils/hooks";
  import { _t } from "@web/core/l10n/translation";

  PaymentScreenPaymentLines.props = {
    ...PaymentScreenPaymentLines.props,
    paymentReferencePopup: { type: Function, optional: true },
  };

  patch(PaymentScreen.prototype, {
    setup() {
      super.setup();
      this.pos = this.pos;
      this.dialog = useService("dialog");
      console.log("ALL Payment Lines:", this.paymentLines); // Debug missing data
    },

    async paymentReferencePopup(line) {
      this.dialog.add(TwoTextInputPopup, {
        title: _t("Payment Details"),
        placeholder1: _t("Payment Reference"),
        placeholder2: _t("Other Details"),
        getPayload: (data) => {
          if (this.selectedPaymentLine) {
            this.selectedPaymentLine.set_payment_reference(
              data['inputValue1'],
              data['inputValue2']
            );
          }
        },
      });
      return;

    },

    get paymentReferencePopupFunction() {
      return this.paymentReferencePopup.bind(this);
    },
  });
