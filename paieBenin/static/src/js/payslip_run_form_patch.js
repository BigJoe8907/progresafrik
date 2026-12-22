/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { PayslipBatchFormController } from "@hr_payroll/views/payslip_run_form/hr_payslip_run_form";
import { serializeDate } from "@web/core/l10n/dates";
import { markup } from "@odoo/owl";

/**
 * 13ème / 14ème mois : au clic sur « Continuer », le lot n'est PAS encore
 * enregistré (resId vide). Le serveur ne peut donc pas lire les options cochées
 * sur le formulaire et applique son exclusion habituelle : tout employé déjà payé
 * sur la période est écarté -> « Aucun enregistrement ».
 *
 * On transmet les deux options par le contexte de l'appel, ce qui permet au
 * serveur de lever l'exclusion même sur un lot non encore sauvegardé.
 */
patch(PayslipBatchFormController.prototype, {
    async selectEmployees() {
        const data = this.model.root.data;
        const employeeListAction = await this.orm.call(
            "hr.payslip.run",
            "action_payroll_hr_version_list_view_payrun",
            [
                [this.model.root.resId],
                serializeDate(data.date_start),
                serializeDate(data.date_end),
                data.structure_id?.id,
                data.company_id?.id,
                data.schedule_pay,
            ],
            {
                context: {
                    bj_is_13th_month: !!data.is_13th_month,
                    bj_is_14th_month: !!data.is_14th_month,
                },
            }
        );
        return this.actionService.doAction({
            ...employeeListAction,
            help: markup(employeeListAction.help),
            context: {
                raw_record: data,
            },
        });
    },
});
