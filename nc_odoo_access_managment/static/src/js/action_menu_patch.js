/** @odoo-module **/
/**
 * Owl 3 patch on ActionMenus.
 *
 * Filters out toolbar items (Action / Print menus) whose key is listed in
 * the server's `nc.access.pack.get_hidden_action_keys(model)` response.
 *
 * Defensive: any failure (module not loaded, network error, etc.) is
 * silently swallowed so the menus keep working.
 */

import { ActionMenus } from "@web/search/action_menus/action_menus";
import { patch } from "@web/core/utils/patch";

patch(ActionMenus.prototype, {
    async getActionItems(props) {
        const result = await super.getActionItems(props);
        try {
            const model = this.props && this.props.resModel;
            if (!model) {
                return result;
            }
            const hidden = await this.orm.call(
                "nc.access.pack",
                "get_hidden_action_keys",
                [model],
            );
            if (hidden && hidden.length) {
                return result.filter((item) => {
                    const key = String(item.key || item.id || "");
                    return !hidden.includes(key);
                });
            }
        } catch (e) {
            // Module not fully installed yet, or transient error.
            // Fail open — never break the menu.
        }
        return result;
    },

    async getPrintItems(props) {
        // Some Odoo versions split toolbar items into action/print.
        const result = await super.getPrintItems
            ? super.getPrintItems(props)
            : [];
        try {
            const model = this.props && this.props.resModel;
            if (!model) {
                return result;
            }
            const hidden = await this.orm.call(
                "nc.access.pack",
                "get_hidden_action_keys",
                [model],
            );
            if (hidden && hidden.length) {
                return result.filter((item) => {
                    const key = String(item.key || item.id || "");
                    return !hidden.includes(key);
                });
            }
        } catch (e) {
            // Fail open.
        }
        return result;
    },
});
