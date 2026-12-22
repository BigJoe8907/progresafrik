import { Component, onMounted, useRef, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";

export class TwoTextInputPopup extends Component {
    static template = "point_of_sale.TwoTextInputPopup";
    static components = { Dialog };
    static props = {
        title: String,
        buttons: { type: Array, optional: true },
        startingValue1: { type: String, optional: true },
        startingValue2: { type: String, optional: true },
        placeholder1: { type: String, optional: true },
        placeholder2: { type: String, optional: true },
        rows: { type: Number, optional: true },
        getPayload: Function,
        close: Function,
    };
    static defaultProps = {
        startingValue1: "",
        startingValue2: "",
        placeholder1: "",
        placeholder2: "",
        rows: 1,
        buttons: [],
    };

    setup() {
        this.state = useState({ inputValue1: this.props.startingValue1, inputValue2: this.props.startingValue2 });
        this.inputRef1 = useRef("input1");
        this.inputRef2 = useRef("input2");
        onMounted(this.onMounted);
    }
    onMounted() {
        this.inputRef1.el.focus();
        this.inputRef1.el.select();
    }
    confirm() {
        this.props.getPayload({ inputValue1: this.state.inputValue1, inputValue2: this.state.inputValue2 });
        this.props.close();
    }

    close() {
        this.props.close();
    }

    buttonClick(button) {
        const lines1 = this.state.inputValue1.split("\n").filter((line) => line !== "");
        const lines2 = this.state.inputValue2.split("\n").filter((line) => line !== "");

        if (lines1.includes(button.label) || lines2.includes(button.label)) {
            this.state.inputValue1 = lines1.filter((line) => line !== button.label).join("\n");
            this.state.inputValue2 = lines2.filter((line) => line !== button.label).join("\n");
            button.isSelected = false;
        } else {
            this.state.inputValue1 = lines1.join("\n");
            this.state.inputValue2 = lines2.join("\n");
            if (lines1.length > 0 || lines2.length > 0) {
                this.state.inputValue1 += "\n";
            }
            this.state.inputValue1 += button.label;
            button.isSelected = true;
        }
    }

    onKeydown(ev) {
        if (this.props.rows === 1 && ev.key.toUpperCase() === "ENTER") {
            this.confirm();
        }
    }
}