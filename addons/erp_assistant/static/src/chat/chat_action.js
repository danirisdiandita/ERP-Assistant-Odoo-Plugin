/** @odoo-module **/

import { Component, onWillDestroy, onWillStart, useEffect, useRef, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { useSetupAction } from "@web/webclient/actions/action_hook";
import { toSegments } from "./segments";

const MODEL = "erp.assistant.conversation";
const STREAM_URL = "/erp_assistant/chat/stream";
const MAX_COMPOSER_HEIGHT = 200;
// Keep following a streaming reply while the thread is within this many pixels of its end.
const FOLLOW_DISTANCE = 120;
// Mirrors check_files in models/message.py, which has the final say: it sniffs each file's bytes.
const ACCESS_LEVELS = ["off", "read", "draft"];
const MAX_FILES = 5;
const MAX_FILE_MB = 5;
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp"];
const TEXT_EXTENSIONS = ["txt", "csv", "tsv", "md", "json", "xml", "log"];
const FILE_ACCEPT = [...IMAGE_TYPES, "application/pdf", "text/*", ...TEXT_EXTENSIONS.map((ext) => `.${ext}`)].join(",");

function fileKind(file) {
    if (IMAGE_TYPES.includes(file.type)) {
        return "image";
    }
    if (file.type === "application/pdf") {
        return "pdf";
    }
    const extension = file.name.split(".").pop().toLowerCase();
    return file.type.startsWith("text/") || TEXT_EXTENSIONS.includes(extension) ? "text" : null;
}

/**
 * Reads a newline-delimited JSON response and calls onEvent for each event.
 */
async function readEvents(response, onEvent) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value, { stream: !done });
        const lines = buffer.split("\n");
        buffer = lines.pop();
        for (const line of lines) {
            if (line.trim()) {
                onEvent(JSON.parse(line));
            }
        }
        if (done) {
            return;
        }
    }
}

export class ChatAction extends Component {
    static template = "erp_assistant.ChatAction";
    static components = { Dropdown, DropdownItem };
    static props = { ...standardActionServiceProps };

    toSegments = toSegments;
    fileAccept = FILE_ACCEPT;

    setup() {
        this.orm = useService("orm");
        this.user = useService("user");
        this.dialog = useService("dialog");
        this.action = useService("action");
        this.notification = useService("notification");
        this.state = useState({
            sessions: [],
            // More chats exist below the loaded ones; the sidebar loads them as it scrolls.
            hasMoreSessions: false,
            loadingSessions: false,
            activeId: false,
            messages: [],
            draft: "",
            // Files picked for the next message: {key, file, name, kind, src}; src previews an image.
            files: [],
            // Files are being dragged over the chat.
            dragging: false,
            sending: false,
            // The reply being streamed while sending: its text so far and the tool running, if any.
            live: null,
            // {id, approved} of the approval card being decided, or null.
            deciding: null,
            // id of the App access card being allowed, or null.
            allowing: null,
            connection: null,
        });
        this.threadRef = useRef("thread");
        this.sessionsEndRef = useRef("sessionsEnd");
        this.composerRef = useRef("composer");
        this.fileInputRef = useRef("fileInput");
        this.nextFileKey = 1;
        onWillDestroy(() => this.releaseFiles(this.state.files));
        this.suggestions = [
            { icon: "fa-file-text-o", text: _t("Create an invoice for Azure Interior: 5 desks at 150") },
            { icon: "fa-user-o", text: _t("Find customer Deco Addict") },
            { icon: "fa-cube", text: _t("Show products with their prices") },
        ];

        // Coming back (from Settings, say), reopen the chat and draft that were open.
        useSetupAction({ getLocalState: () => ({ activeId: this.state.activeId, draft: this.state.draft }) });
        onWillStart(() => Promise.all([this.loadMoreSessions(), this.loadConnection(), this.restore(this.props.state)]));
        useEffect(
            (end) => {
                if (!end) {
                    return;
                }
                const observer = new IntersectionObserver((entries) => {
                    if (entries.some((entry) => entry.isIntersecting)) {
                        this.loadMoreSessions();
                    }
                }, { root: end.parentElement, rootMargin: "200px" });
                observer.observe(end);
                return () => observer.disconnect();
            },
            // A new observer after each page also catches a list still too short to scroll.
            () => [this.sessionsEndRef.el, this.state.sessions.length]
        );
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
            () => {
                const thread = this.threadRef.el;
                if (thread && thread.scrollHeight - thread.scrollTop - thread.clientHeight < FOLLOW_DISTANCE) {
                    thread.scrollTop = thread.scrollHeight;
                }
            },
            () => [this.state.live?.text, this.state.live?.tool]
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
        return !this.state.connection.can_use;
    }

    get canSend() {
        return Boolean(this.state.draft.trim() || this.state.files.length) && !this.state.sending && !this.isLocked;
    }

    get composerPlaceholder() {
        if (!this.state.connection.connected) {
            return _t("Connect an AI provider to start chatting");
        }
        return this.isLocked ? _t("Ask your administrator for access to start chatting") : _t("Ask ERP Assistant");
    }

    async loadMoreSessions() {
        if (this.state.loadingSessions) {
            return;
        }
        this.state.loadingSessions = true;
        try {
            const known = new Set(this.state.sessions.map((session) => session.id));
            const page = await this.orm.call(MODEL, "get_chat_sessions", [this.state.sessions.length]);
            this.state.sessions = [...this.state.sessions, ...page.sessions.filter((session) => !known.has(session.id))];
            this.state.hasMoreSessions = page.has_more;
        } finally {
            this.state.loadingSessions = false;
        }
    }

    async restore(saved) {
        this.state.draft = saved?.draft || "";
        if (saved?.activeId) {
            try {
                await this.openSession(saved.activeId);
            } catch {
                // Deleted meanwhile (in another tab): start on a new chat instead.
                this.state.activeId = false;
                this.state.messages = [];
            }
        }
    }

    removeSession(id) {
        this.state.sessions = this.state.sessions.filter((session) => session.id !== id);
    }

    async loadConnection() {
        this.state.connection = await this.orm.call("erp.assistant.connection", "get_status", []);
    }

    openSettings() {
        return this.action.doAction("erp_assistant.settings_page_action");
    }

    newChat() {
        this.state.activeId = false;
        this.state.messages = [];
        this.state.draft = "";
        this.releaseFiles(this.state.files);
        this.state.files = [];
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
        await this.resume(sessionId);
    }

    isAccessAllowed(card) {
        return ACCESS_LEVELS.indexOf(card.level) >= ACCESS_LEVELS.indexOf(card.requested);
    }

    accessLabel(level) {
        return level === "draft" ? _t("Drafts") : _t("Read");
    }

    async allowApp(card, level) {
        if (this.state.allowing) {
            return;
        }
        const sessionId = this.state.activeId;
        this.state.allowing = card.id;
        try {
            await this.orm.call("erp.assistant.access", "allow_app", [card.app, level, sessionId]);
        } finally {
            this.state.allowing = null;
        }
        await this.resume(sessionId);
    }

    /** The assistant carries on after a decision on one of its cards. */
    async resume(sessionId) {
        if (sessionId !== this.state.activeId) {
            return;
        }
        this.state.messages = await this.orm.call(MODEL, "get_chat_messages", [[sessionId]]);
        if (this.state.sending || sessionId !== this.state.activeId) {
            return;
        }
        const { result, failure } = await this.stream("", []);
        if (!result) {
            this.notification.add(failure, { type: "danger" });
            return;
        }
        this.showResult(result);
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
                this.removeSession(session.id);
            },
            cancel: () => {},
        });
    }

    async send(text = this.state.draft) {
        text = text.trim();
        const files = this.state.files;
        if ((!text && !files.length) || this.state.sending || this.isLocked) {
            return;
        }
        const previousMessages = this.state.messages;
        const previousActiveId = this.state.activeId;
        this.state.draft = "";
        this.state.files = [];
        this.state.messages = [
            ...previousMessages,
            { id: `pending-${Date.now()}`, role: "user", content: text, files },
        ];
        const { result, failure } = await this.stream(text, files);
        if (!result) {
            // Nothing was saved: the server rolls back a reply that did not finish.
            this.state.messages = previousMessages;
            this.state.draft = text;
            this.state.files = files;
            this.notification.add(failure, { type: "danger" });
            if (!previousActiveId && this.state.activeId) {
                this.removeSession(this.state.activeId);
            }
            this.state.activeId = previousActiveId;
            return;
        }
        this.releaseFiles(files);
        this.showResult(result);
    }

    /** Streams one turn into ``state.live``; returns ``{result}`` or ``{failure}``. */
    async stream(text, files) {
        this.state.sending = true;
        this.state.live = { text: "", tool: "" };
        let result = null;
        let failure = _t("The reply was interrupted. Please try again.");
        try {
            const response = await fetch(STREAM_URL, { method: "POST", body: this.streamForm(text, files) });
            if (!response.ok || !response.headers.get("Content-Type")?.includes("ndjson")) {
                throw new Error("Unexpected response");
            }
            await readEvents(response, (event) => {
                if (event.type === "done") {
                    result = event;
                } else if (event.type === "error") {
                    failure = event.message;
                } else {
                    this.onStreamEvent(event);
                }
            });
        } catch {
            failure = _t("Could not reach the server. Reload the page and try again.");
        } finally {
            this.state.sending = false;
            this.state.live = null;
        }
        return { result, failure };
    }

    showResult(result) {
        this.state.activeId = result.session.id;
        this.state.messages = result.messages;
        this.state.sessions = [result.session, ...this.state.sessions.filter((s) => s.id !== result.session.id)];
    }

    streamForm(text, files) {
        const form = new FormData();
        form.append("csrf_token", odoo.csrf_token);
        form.append("text", text);
        for (const { file } of files) {
            form.append("files", file);
        }
        form.append("conversation_id", this.state.activeId || "");
        form.append("allowed_company_ids", JSON.stringify(this.user.context.allowed_company_ids || []));
        return form;
    }

    onStreamEvent(event) {
        const live = this.state.live;
        if (event.type === "session") {
            this.state.activeId = event.session.id;
            if (!this.state.sessions.some((session) => session.id === event.session.id)) {
                this.state.sessions = [event.session, ...this.state.sessions];
            }
        } else if (event.type === "text") {
            // Text after a tool call is a new paragraph of the same reply.
            if (live.tool && live.text) {
                live.text = live.text.trimEnd() + "\n\n";
            }
            live.tool = "";
            live.text += event.text;
        } else if (event.type === "tool") {
            live.tool = event.name;
        }
    }

    addFiles(fileList) {
        if (this.isLocked || this.state.sending) {
            return;
        }
        const added = [];
        for (const file of fileList) {
            const kind = fileKind(file);
            if (!kind) {
                this.notification.add(
                    _t("%s can't be read. Attach images (PNG, JPEG, GIF, WebP), PDFs or text files such as TXT or CSV.", file.name),
                    { type: "warning" }
                );
            } else if (file.size > MAX_FILE_MB * 1024 * 1024) {
                this.notification.add(_t("%s is larger than %s MB.", file.name, MAX_FILE_MB), { type: "warning" });
            } else if (!file.size) {
                this.notification.add(_t("%s is empty.", file.name), { type: "warning" });
            } else if (this.state.files.length + added.length >= MAX_FILES) {
                this.notification.add(_t("Attach at most %s files to one message.", MAX_FILES), { type: "warning" });
                break;
            } else {
                const src = kind === "image" ? URL.createObjectURL(file) : null;
                added.push({ key: this.nextFileKey++, file, name: file.name, kind, src });
            }
        }
        this.state.files = [...this.state.files, ...added];
        this.composerRef.el?.focus();
    }

    removeFile(pending) {
        this.releaseFiles([pending]);
        this.state.files = this.state.files.filter((file) => file.key !== pending.key);
        this.composerRef.el?.focus();
    }

    releaseFiles(files) {
        for (const file of files) {
            if (file.src) {
                URL.revokeObjectURL(file.src);
            }
        }
    }

    /**
     * How a file chip shows a file: one picked in the composer already is a view;
     * a sent one ({id, name, mimetype}) is served by Odoo.
     */
    fileView(file) {
        if (!file.mimetype) {
            return file;
        }
        const kind = file.mimetype.startsWith("image/") ? "image" : file.mimetype === "application/pdf" ? "pdf" : "text";
        return {
            name: file.name,
            kind,
            src: kind === "image" ? `/web/image/${file.id}` : null,
            href: `/web/content/${file.id}`,
        };
    }

    openFilePicker() {
        this.fileInputRef.el?.click();
    }

    onFilesPicked(ev) {
        this.addFiles(ev.target.files);
        ev.target.value = "";
    }

    onComposerPaste(ev) {
        if (ev.clipboardData?.files.length) {
            ev.preventDefault();
            this.addFiles(ev.clipboardData.files);
        }
    }

    hasDraggedFiles(ev) {
        return ev.dataTransfer?.types.includes("Files") && !this.isLocked && !this.state.sending;
    }

    onDragOver(ev) {
        if (this.hasDraggedFiles(ev)) {
            ev.preventDefault();
            this.state.dragging = true;
        }
    }

    onDragLeave(ev) {
        if (!ev.currentTarget.contains(ev.relatedTarget)) {
            this.state.dragging = false;
        }
    }

    onDrop(ev) {
        this.state.dragging = false;
        if (this.hasDraggedFiles(ev)) {
            ev.preventDefault();
            this.addFiles(ev.dataTransfer.files);
        }
    }

    toolLabel(name) {
        const words = name.replace(/_/g, " ");
        return words.charAt(0).toUpperCase() + words.slice(1);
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
