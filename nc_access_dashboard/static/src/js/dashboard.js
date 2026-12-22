/** @odoo-module **/

import { registry } from "@web/core/registry";
import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

const REFRESH_INTERVAL_MS = 60_000;

export class NcAccessDashboard extends Component {
    static template = "nc_access_dashboard.Dashboard";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            data: null,
            loading: true,
            error: null,
            lastRefreshed: null,
        });

        onWillStart(async () => {
            await this.refresh();
            this._refreshTimer = setInterval(
                () => this.refresh(),
                REFRESH_INTERVAL_MS,
            );
        });

        onWillUnmount(() => {
            if (this._refreshTimer) {
                clearInterval(this._refreshTimer);
                this._refreshTimer = null;
            }
        });
    }

    // --------------------------------------------------------------
    // Data
    // --------------------------------------------------------------
    async refresh() {
        this.state.loading = true;
        this.state.error = null;
        try {
            const data = await this.orm.call(
                "nc.access.dashboard",
                "get_dashboard_data",
                [],
            );
            this.state.data = data;
            this.state.lastRefreshed = new Date();
        } catch (err) {
            this.state.error =
                (err && (err.message || err.data?.message)) ||
                "Failed to load dashboard data.";
        } finally {
            this.state.loading = false;
        }
    }

    // --------------------------------------------------------------
    // Click-throughs
    // --------------------------------------------------------------
    _startOfTodayIso() {
        const d = new Date();
        d.setHours(0, 0, 0, 0);
        return d.toISOString().slice(0, 19).replace("T", " ");
    }

    openAuditToday() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "nc.audit.log",
            name: "Audit Entries Today",
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: [["create_date", ">=", this._startOfTodayIso()]],
        });
    }

    openAuditWeek() {
        const d = new Date();
        d.setHours(0, 0, 0, 0);
        d.setDate(d.getDate() - 7);
        const iso = d.toISOString().slice(0, 19).replace("T", " ");
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "nc.audit.log",
            name: "Audit Entries — Last 7 Days",
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: [["create_date", ">=", iso]],
        });
    }

    openActiveUsers() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "res.users",
            name: "Active Users",
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: [
                ["active", "=", true],
                ["share", "=", false],
            ],
        });
    }

    openPacks() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "nc.access.pack",
            name: "Access Packs",
            views: [
                [false, "list"],
                [false, "form"],
            ],
        });
    }

    openProfiles() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "nc.user.profile",
            name: "Profiles",
            views: [
                [false, "list"],
                [false, "form"],
            ],
        });
    }

    openExpiredPasswords() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "res.users",
            name: "Users with Expired Password",
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: [
                ["active", "=", true],
                ["nc_is_password_expired", "=", true],
            ],
        });
    }

    openExpiringSoon() {
        const d = new Date();
        d.setHours(0, 0, 0, 0);
        const todayIso = d.toISOString().slice(0, 10);
        const in7 = new Date(d);
        in7.setDate(in7.getDate() + 7);
        const in7Iso = in7.toISOString().slice(0, 10);
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "res.users",
            name: "Passwords Expiring Soon",
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: [
                ["active", "=", true],
                ["nc_is_password_expired", "=", false],
                ["nc_password_expires_at", ">=", todayIso],
                ["nc_password_expires_at", "<=", in7Iso],
            ],
        });
    }

    openSessions() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "nc.session.activity",
            name: "Recent Sessions",
            views: [
                [false, "list"],
                [false, "form"],
            ],
        });
    }

    formatRefreshed() {
        if (!this.state.lastRefreshed) {
            return "";
        }
        return this.state.lastRefreshed.toLocaleTimeString();
    }
}

registry
    .category("actions")
    .add("nc_access_dashboard", NcAccessDashboard);
