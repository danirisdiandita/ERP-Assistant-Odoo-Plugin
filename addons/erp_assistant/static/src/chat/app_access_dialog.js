/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _lt, _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";

export const LEVELS = [
    { id: "off", label: _lt("Off"), buttonClass: "btn-outline-secondary" },
    { id: "read", label: _lt("Read"), buttonClass: "btn-outline-primary" },
    { id: "draft", label: _lt("Drafts"), buttonClass: "btn-outline-warning" },
];

export class AppAccessDialog extends Component {
    static template = "erp_assistant.AppAccessDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        // From erp.assistant.access.get_app_access(): [{module, name, level, models}].
        apps: Array,
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.levels = LEVELS;
        this.state = useState({
            saving: false,
            levels: Object.fromEntries(this.props.apps.map((app) => [app.module, app.level])),
        });
    }

    get title() {
        return _t("App access");
    }

    setLevel(app, level) {
        this.state.levels[app.module] = level.id;
    }

    modelCount(app) {
        return app.models === 1 ? _t("1 model") : _t("%s models", app.models);
    }

    async save() {
        this.state.saving = true;
        try {
            await this.orm.call("erp.assistant.access", "save_app_access", [this.state.levels]);
        } finally {
            this.state.saving = false;
        }
        this.notification.add(_t("App access saved."), { type: "success" });
        this.props.close();
    }
}
