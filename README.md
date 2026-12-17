# ERP Assistant Odoo Plugin

An AI chat assistant that works inside Odoo. Users ask in plain language and the
assistant acts through tools, with the user's own access rights. The first skill
creates draft customer invoices.

- **Odoo:** 17.0 (Community)
- **AI providers:** Claude (Anthropic), OpenAI, OpenRouter

## Modules

| Module | Purpose |
|---|---|
| `erp_assistant` | Chat, agent loop, provider settings, tool registry |
| `erp_assistant_account` | Invoice tools: find customers/products, create draft invoices |

## Quick start

```bash
cp .env.example .env          # optional: put API keys here
docker compose up -d --build
docker compose exec odoo odoo -d dev -i erp_assistant_account --stop-after-init --no-http
docker compose restart odoo
```

Open http://localhost:8069, set the provider and key in **Settings → ERP Assistant**,
then start a chat under **ERP Assistant → Chats**.

See [AGENTS.md](AGENTS.md) for development commands, conventions and architecture.

## License

LGPL-3
