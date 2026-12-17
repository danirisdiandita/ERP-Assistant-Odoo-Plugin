/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _lt, _t } from "@web/core/l10n/translation";
import { RPCError } from "@web/core/network/rpc_service";
import { useAutofocus, useService } from "@web/core/utils/hooks";

export const TABS = [
    {
        id: "openrouter",
        label: _lt("OpenRouter"),
        provider: "openrouter",
        modelRequired: true,
        modelPlaceholder: _lt("Model ID from openrouter.ai/models"),
        connect: null,
    },
    {
        id: "claude",
        label: _lt("Claude"),
        provider: "anthropic",
        modelRequired: false,
        modelPlaceholder: _lt("claude-opus-5-5 (default)"),
        connect: {
            label: _lt("Connect with Claude Code"),
            comingSoon: _lt("Connecting from Claude Code is coming soon. Use an API key for now."),
        },
    },
    {
        id: "chatgpt",
        label: _lt("ChatGPT"),
        provider: "openai",
        modelRequired: true,
        modelPlaceholder: _lt("Model ID, e.g. from platform.openai.com/docs/models"),
        connect: {
            label: _lt("Connect with Codex"),
            comingSoon: _lt("Connecting from Codex is coming soon. Use an API key for now."),
        },
    },
];

export class ConnectAIDialog extends Component {
    static template = "erp_assistant.ConnectAIDialog";
    static components = { Dialog };
    static props = { close: Function, onConnected: Function };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.tabs = TABS;
        this.state = useState({
            activeId: TABS[0].id,
            saving: false,
            // One form per tab, so switching tabs keeps what was typed.
            forms: Object.fromEntries(TABS.map((tab) => [tab.id, { apiKey: "", model: "", error: "" }])),
        });
        useAutofocus({ refName: "apiKey" });
    }

    get title() {
        return _t("Connect AI");
    }

    get tab() {
        return TABS.find((tab) => tab.id === this.state.activeId);
    }

    get form() {
        return this.state.forms[this.state.activeId];
    }

    get canSave() {
        const { apiKey, model } = this.form;
        return Boolean(apiKey.trim()) && (!this.tab.modelRequired || Boolean(model.trim())) && !this.state.saving;
    }

    selectTab(id) {
        if (!this.state.saving) {
            this.state.activeId = id;
        }
    }

    async save() {
        if (!this.canSave) {
            return;
        }
        const { tab, form } = this;
        this.state.saving = true;
        form.error = "";
        let connection;
        try {
            connection = await this.orm.call("erp.assistant.connection", "save_api_key", [
                tab.provider,
                form.apiKey,
                form.model,
            ]);
        } catch (error) {
            if (!(error instanceof RPCError)) {
                throw error;
            }
            form.error = error.data?.message || error.message;
            return;
        } finally {
            this.state.saving = false;
        }
        this.props.onConnected(connection);
        this.notification.add(_t("Connected to %s", tab.label.toString()), { type: "success" });
        this.props.close();
    }

    connectLocal() {
        this.notification.add(this.tab.connect.comingSoon.toString(), { type: "info" });
    }
}
