/** @odoo-module **/

import { Component, onWillStart, useEffect, useRef, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { AppAccessDialog } from "./app_access_dialog";
import { ConnectAIDialog } from "./connect_ai_dialog";
import { toSegments } from "./segments";

const MODEL = "erp.assistant.conversation";
const MAX_COMPOSER_HEIGHT = 200;

export class ChatAction extends Component {
    static template = "erp_assistant.ChatAction";
    static components = { Dropdown, DropdownItem };
    static props = { ...standardActionServiceProps };

    toSegments = toSegments;

    setup() {
        this.orm = useService("orm");
        this.user = useService("user");
        this.dialog = useService("dialog");
        this.state = useState({
            sessions: [],
            activeId: false,
            messages: [],
            draft: "",
            sending: false,
            // {id, approved} of the approval card being decided, or null.
            deciding: null,
            connection: null,
        });
        this.threadRef = useRef("thread");
        this.composerRef = useRef("composer");
        this.suggestions = [
            { icon: "fa-file-text-o", text: _t("Create an invoice for Azure Interior: 5 desks at 150") },
            { icon: "fa-user-o", text: _t("Find customer Deco Addict") },
            { icon: "fa-cube", text: _t("Show products with their prices") },
        ];

        onWillStart(() => Promise.all([this.loadSessions(), this.loadConnection()]));
        // The composer is a different element in the empty and thread layouts,
        // so focus it after each render that can swap or re-enable it.
        useEffect(
            () => {
                const thread = this.threadRef.el;
                if (thread) {
                    thread.scrollTop = thread.scrollHeight;
                }
                if (!this.state.sending) {
                    this.composerRef.el?.focus();
                }
            },
            () => [this.state.messages.length, this.state.sending, this.state.activeId, this.isLocked]
        );
        useEffect(
            () => this.resizeComposer(),
            () => [this.state.draft]
        );
    }

    get userInitials() {
        return this.user.name
            .split(/\s+/)
            .filter(Boolean)
            .slice(0, 2)
            .map((word) => word[0].toUpperCase())
            .join("");
    }

    get isLocked() {
        return !this.state.connection.connected;
    }

    get canSend() {
        return Boolean(this.state.draft.trim()) && !this.state.sending && !this.isLocked;
    }

    get composerPlaceholder() {
        return this.isLocked ? _t("Connect an AI provider to start chatting") : _t("Ask ERP Assistant");
    }

    async loadSessions() {
        this.state.sessions = await this.orm.call(MODEL, "get_chat_sessions", []);
    }

    async loadConnection() {
        this.state.connection = await this.orm.call("erp.assistant.connection", "get_status", []);
    }

    async openAISettings() {
        const settings = await this.orm.call("erp.assistant.connection", "get_settings", []);
        this.dialog.add(ConnectAIDialog, {
            settings,
            connected: this.state.connection.connected,
            onConnected: (connection) => {
                this.state.connection = connection;
            },
        });
    }

    async openAppAccess() {
        const apps = await this.orm.call("erp.assistant.access", "get_app_access", []);
        this.dialog.add(AppAccessDialog, { apps });
    }

    newChat() {
        this.state.activeId = false;
        this.state.messages = [];
        this.state.draft = "";
        this.composerRef.el?.focus();
    }

    async openSession(id) {
        if (this.state.sending || id === this.state.activeId) {
            return;
        }
        this.state.activeId = id;
        this.state.messages = await this.orm.call(MODEL, "get_chat_messages", [[id]]);
    }

    async decide(action, approved) {
        if (this.state.deciding) {
            return;
        }
        const sessionId = this.state.activeId;
        this.state.deciding = { id: action.id, approved };
        try {
            await this.orm.call("erp.assistant.action", "decide_action", [action.id, approved]);
        } finally {
            this.state.deciding = null;
        }
        if (sessionId === this.state.activeId) {
            this.state.messages = await this.orm.call(MODEL, "get_chat_messages", [[sessionId]]);
        }
    }

    isDeciding(action, approved) {
        return this.state.deciding?.id === action.id && this.state.deciding.approved === approved;
    }

    deleteSession(session) {
        this.dialog.add(ConfirmationDialog, {
            title: _t("Delete chat?"),
            body: _t('"%s" and all its messages will be permanently deleted.', session.name),
            confirmLabel: _t("Delete"),
            confirmClass: "btn-danger",
            confirm: async () => {
                await this.orm.unlink(MODEL, [session.id]);
                if (session.id === this.state.activeId) {
                    this.newChat();
                }
                await this.loadSessions();
            },
            cancel: () => {},
        });
    }

    async send(text = this.state.draft) {
        text = text.trim();
        if (!text || this.state.sending || this.isLocked) {
            return;
        }
        const previousMessages = this.state.messages;
        this.state.sending = true;
        this.state.draft = "";
        this.state.messages = [...previousMessages, { id: `pending-${Date.now()}`, role: "user", content: text }];
        let result;
        try {
            result = await this.orm.call(MODEL, "send_chat_message", [this.state.activeId, text]);
        } catch (error) {
            this.state.messages = previousMessages;
            this.state.draft = text;
            throw error;
        } finally {
            this.state.sending = false;
        }
        this.state.activeId = result.session.id;
        this.state.messages = result.messages;
        await this.loadSessions();
    }

    onComposerKeydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
            ev.preventDefault();
            this.send();
        }
    }

    resizeComposer() {
        const textarea = this.composerRef.el;
        if (textarea) {
            textarea.style.height = "auto";
            textarea.style.height = `${Math.min(textarea.scrollHeight, MAX_COMPOSER_HEIGHT)}px`;
        }
    }
}

registry.category("actions").add("erp_assistant.chat", ChatAction);
