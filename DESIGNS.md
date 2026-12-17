# DESIGNS.md

Interface rules for every ERP Assistant screen. The goal is a slick, consistent
interface that feels native to Odoo, never like a raw web page.

## 1. Never use browser-default UI

Browser popups look foreign, can't be styled or translated well, block the page,
and show the server address ("127.0.0.1:8069 says") as their title.

| Don't | Do |
|---|---|
| `window.confirm(...)` | `ConfirmationDialog` from `@web/core/confirmation_dialog/confirmation_dialog` |
| `window.alert(...)` | `notification` service for short feedback; `AlertDialog` only when the user must read it |
| `window.prompt(...)` | A small OWL `Dialog` component with a proper input |
| Native `title` tooltips for important information | Visible text, or Odoo's `popover` service |
| Unstyled `<select>`, `<input type=file>` as the main control | Odoo field widgets or Bootstrap-styled controls |

`tests/test_design_rules.py` fails if `window.confirm`, `alert` or `prompt` appears
in `static/src/`.

## 2. Dialogs

- Open dialogs with the `dialog` service: `this.dialog.add(Component, props)`.
- **Title** is a short question or action: "Delete chat?", "Connect AI".
- **Body** says what will happen, naming the object: `"Q3 invoices" and all its
  messages will be permanently deleted.` Keep it to one or two sentences.
- **Buttons** are verbs, never "OK"/"Yes": "Delete", "Save and connect", "Cancel".
  The primary action comes first (Odoo's footer order).
- **Destructive actions** use `confirmClass: "btn-danger"` and say what is lost.
- Escape and the close button cancel. Never make a dialog that can't be dismissed.
- Reuse Odoo's `Dialog` / `ConfirmationDialog` before writing a custom modal.
  Custom dialogs (like `ConnectAIDialog`) wrap `Dialog` so they get the same
  header, footer, focus trap and keyboard handling.

## 3. Feedback

- Success after an action the user can see happen (a row disappears): no message.
- Success that isn't visible, or info: `notification.add(text, { type: "success" | "info" })`.
- Errors from the server: let Odoo's error dialog show `UserError` text; write those
  messages so a non-technical user knows what to do next.
- Work in progress: disable the triggering control and show an inline indicator
  (the chat's typing dots), not a blocking overlay.

## 4. Look and feel

- Build on Odoo's Bootstrap classes and SCSS variables (`$o-brand-primary`,
  `$border-color`, spacing utilities). No hard-coded brand colors.
- Scope custom styles under the component root class (`.o_erp_assistant_chat`)
  so they never leak into other Odoo screens.
- Generous spacing, rounded corners, one clear primary action per area.
- Every empty state gets a helpful message and, where possible, a next action.
- Hover-only controls (like the sidebar trash icon) must also be reachable by
  keyboard and have an `aria-label` or `title`.
- Disabled states explain why (the locked chat shows a Connect AI button or a notice).

## 5. Text

- Wrap every UI string in `_t()` (JS) or `_()` (Python).
- Sentence case for titles and buttons: "New chat", not "New Chat".
- Plain words, no jargon or internal names ("provider", not "FACTORIES").

## 6. Checking a UI change

Open the screen in a real browser (Playwright with the system Chrome works) and
look at it: the default state, the empty state, the locked state, and every dialog.
Check there are no JavaScript errors in the console.
