/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _lt, _t } from "@web/core/l10n/translation";
import { RPCError } from "@web/core/network/rpc_service";
import { MultiRecordSelector } from "@web/core/record_selectors/multi_record_selector";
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
        models: [
            { id: "", label: _lt("Claude Opus 5.5 (default)") },
            { id: "claude-sonnet-5-5", label: _lt("Claude Sonnet 5.5") },
            { id: "claude-haiku-5-5", label: _lt("Claude Haiku 5.5") },
            { id: "claude-fable-5-2", label: _lt("Claude Fable 5.2") },
        ],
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

export const AUDIENCES = [
    { id: "me", label: _lt("Only me") },
    { id: "everyone", label: _lt("Everyone") },
    { id: "members", label: _lt("Selected people") },
];

export class ConnectAIDialog extends Component {
    static template = "erp_assistant.ConnectAIDialog";
    static components = { Dialog, MultiRecordSelector };
    static props = {
        close: Function,
        onConnected: Function,
        // From erp.assistant.connection.get_settings(): {provider, model, has_key, audience}.
        settings: Object,
        connected: Boolean,
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.user = useService("user");
        this.tabs = TABS;
        this.audiences = AUDIENCES;
        this.userDomain = [["share", "=", false]];
        const { provider, model } = this.props.settings;
        const current = TABS.find((tab) => tab.provider === provider);
        this.state = useState({
            activeId: (current || TABS[0]).id,
            saving: false,
            audience: this.initialAudience(this.props.settings.audience),
            // One form per tab, so switching tabs keeps what was typed.
            forms: Object.fromEntries(
                TABS.map((tab) => [tab.id, { apiKey: "", model: tab === current ? model : "", error: "" }])
            ),
        });
        useAutofocus({ refName: "apiKey" });
    }

    initialAudience({ mode, user_ids }) {
        const onlyMe = mode === "members" && user_ids.length === 1 && user_ids[0] === this.user.userId;
        return { id: onlyMe ? "me" : mode, userIds: mode === "members" ? [...user_ids] : [] };
    }

    get audiencePayload() {
        const { id, userIds } = this.state.audience;
        if (id === "everyone") {
            return { mode: "everyone", user_ids: [] };
        }
        return { mode: "members", user_ids: id === "me" ? [this.user.userId] : userIds };
    }

    setAudience(id) {
        this.state.audience.id = id;
    }

    setMembers(userIds) {
        this.state.audience.userIds = userIds;
    }

    get title() {
        return this.props.connected ? _t("AI settings") : _t("Connect AI");
    }

    isCurrent(tab) {
        return this.props.connected && tab.provider === this.props.settings.provider;
    }

    get hasKey() {
        return Boolean(this.props.settings.has_key[this.tab.provider]);
    }

    get modelOptions() {
        const { models } = this.tab;
        const model = this.form.model;
        return models.some((option) => option.id === model) ? models : [...models, { id: model, label: model }];
    }

    get tab() {
        return TABS.find((tab) => tab.id === this.state.activeId);
    }

    get form() {
        return this.state.forms[this.state.activeId];
    }

    get canSave() {
        const { apiKey, model } = this.form;
        const { id, userIds } = this.state.audience;
        return (
            (Boolean(apiKey.trim()) || this.hasKey) &&
            (!this.tab.modelRequired || Boolean(model.trim())) &&
            (id !== "members" || userIds.length > 0) &&
            !this.state.saving
        );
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
                this.audiencePayload,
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
        const message = this.props.connected ? _t("Settings saved. Using %s.", tab.label.toString())
            : _t("Connected to %s", tab.label.toString());
        this.notification.add(message, { type: "success" });
        this.props.close();
    }

    connectLocal() {
        this.notification.add(this.tab.connect.comingSoon.toString(), { type: "info" });
    }
}
