/** @odoo-module **/
/**
 * Per-user Model-CRUD button hiding.
 *
 * The per-model flags come from `session_info` (see models/ir_http.py →
 * nc.access.pack._get_user_flags), so they only apply to users covered
 * by an active pack — unlike inherited views, which would apply to
 * everyone.
 *
 * The activeActions are mutated BEFORE the original setup() runs: the
 * FormController caches them into `canCreate` / `canEdit` / ... during
 * setup, so a post-super mutation only affects lazy readers (lists) and
 * misses the form buttons.
 *
 * Cosmetic layer only: the real enforcement is the RPC gate in
 * controllers/dataset.py (web_save / unlink / copy / action_archive...).
 */

import { patch } from "@web/core/utils/patch";
import { session } from "@web/session";
import { ListController } from "@web/views/list/list_controller";
import { FormController } from "@web/views/form/form_controller";
import { KanbanController } from "@web/views/kanban/kanban_controller";

const CRUD = session.nc_model_crud || {};
const READONLY_ALL = Boolean(session.nc_readonly_system);

function applyCrudFlags(resModel, archInfo) {
    try {
        const aa = archInfo && archInfo.activeActions;
        if (!resModel || !aa) {
            return;
        }
        const flags = CRUD[resModel] || {};
        if (READONLY_ALL || flags.create) {
            aa.create = false;
            aa.createGroups = false;
        }
        if (READONLY_ALL || flags.edit) {
            aa.edit = false;
        }
        if (READONLY_ALL || flags.delete) {
            aa.delete = false;
            aa.unlink = false;
        }
        if (READONLY_ALL || flags.duplicate) {
            aa.duplicate = false;
        }
        if (flags.export) {
            aa.export_xlsx = false;
            aa.exportXlsx = false;
        }
    } catch (e) {
        // Fail open — never break a view.
    }
}

for (const Controller of [ListController, FormController, KanbanController]) {
    patch(Controller.prototype, {
        setup() {
            // BEFORE super: the controllers cache these flags in setup().
            applyCrudFlags(
                this.props && this.props.resModel,
                this.props && this.props.archInfo
            );
            super.setup(...arguments);
        },
    });
}
