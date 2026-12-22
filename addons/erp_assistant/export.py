"""A chat as a Markdown file, from the messages its owner sees on the chat screen."""
import re

from odoo import _

_LOCAL_LINK = re.compile(r"\]\((?=/(?!/))")
_HTML = re.compile(r"<(?=[A-Za-z/!?])")


def chat_to_markdown(title, exported_on, messages, base_url):
    """``messages`` is what ``get_chat_messages`` returns; ``base_url`` makes record links work outside Odoo."""
    title = " ".join(title.split())
    blocks = [f"# {_safe(title)}", _("Exported from ERP Assistant on %s", exported_on)]
    author = None
    for message in messages:
        role = message["role"]
        if role in AUTHORS and role != author:
            author = role
            blocks.append(f"## {AUTHORS[role]()}")
        blocks.append(RENDERERS[role](message))
    return _LOCAL_LINK.sub(lambda _match: f"]({base_url}", "\n\n".join(blocks)) + "\n"


def _safe(text):
    """Chats quote customers and suppliers. As on the chat screen, their HTML and images stay
    text, so opening the file loads nothing. Entities, unlike backslashes, can't be cancelled
    by a backslash already in the text."""
    return _HTML.sub("&lt;", text).replace("![", "&#33;[")


def _link(label, url):
    label = _safe(label).replace("[", "(").replace("]", ")")
    return f"[{label}]({url})" if url else label


def _quote(lines):
    return "\n".join(f"> {line}" if line.strip() else ">" for line in "\n".join(lines).split("\n"))


def _user(message):
    # The user types plain text, where a line break is a line break.
    lines = [_safe(message["content"]).replace("\n", "  \n")] if message["content"] else []
    if message["files"]:
        lines.append(_("Files: %s", ", ".join(_safe(file["name"]) for file in message["files"])))
    return "\n\n".join(lines)


def _assistant(message):
    return _safe(message["content"])


def _error(message):
    return _quote([_("Error: %s", _safe(message["content"]))])


def _action(message):
    action = message["action"]
    rows = []
    for row in action["preview"]:
        value = _safe(str(row["value"])).replace("\n", "  \n  ")
        # A row without a label continues the one above, such as the body of an email. The two
        # spaces at the end keep its line breaks.
        rows.append(f"- {_safe(row['label'])}: {value}  " if row["label"] else f"  {value}  ")
    result = action["result"] or {}
    record = _link(result.get("display_name") or "", result.get("url"))
    outcome = {
        "pending": _("Waiting for approval"),
        "done": _("Approved and done: %s", record) if record else _("Approved and done"),
        "undone": _("Undone"),
        "cancelled": _("Cancelled"),
        "expired": _("Expired"),
        "failed": _("Failed: %s", _safe(action["error"] or "")),
    }[action["state"]]
    return _quote([f"**{_safe(action['summary'])}**", "", *rows, *([""] if rows else []), outcome])


def _plan(message):
    states = {"todo": _("to do"), "waiting": _("waiting for approval"), "done": _("done"),
              "cancelled": _("cancelled"), "failed": _("failed"), "undone": _("undone")}
    steps = [
        f"{number}. {_link(step['title'], step['url'])} ({states[step['state']]})"
        for number, step in enumerate(message["plan"]["steps"], start=1)
    ]
    return _quote([f"**{_safe(message['plan']['title'])}**", "", *steps])


def _apps(message):
    return _quote([_("Apps: %s", ", ".join(_safe(app["name"]) for app in message["apps"]))])


def _access(message):
    return _quote([_("App access requested: %s", _safe(message["name"])), "", _safe(message["reason"])])


AUTHORS = {"user": lambda: _("You"), "assistant": lambda: _("Assistant")}
RENDERERS = {
    "user": _user,
    "assistant": _assistant,
    "error": _error,
    "action": _action,
    "plan": _plan,
    "apps": _apps,
    "access": _access,
}
