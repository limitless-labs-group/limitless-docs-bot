# Limitless Docs Bot

A Telegram bot for the [Limitless Exchange](https://limitless.exchange) documentation, powered by GPT-5.4 and the Mintlify MCP search API.

## Features

- 🔍 **Live doc search** via Mintlify MCP — always up-to-date answers from the canonical docs
- 📚 **Source links** — every answer includes links to the most relevant doc pages
- 💬 **Conversation memory** — maintains context across a 30-minute session window
- ⚡ **Topic shortcuts** — inline buttons for Getting Started, API Reference, SDKs, WebSocket
- 🌍 **ToS & eligibility** — accurately answers jurisdiction/restricted countries questions from the live Terms of Service

## Setup

### 1. Clone & install

```bash
git clone https://github.com/limitless-labs-group/limitless-docs-bot.git
cd limitless-docs-bot
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure

```bash
cp .env.example .env
```

Edit `.env`:

```
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
OPENAI_API_KEY=your_openai_api_key
MCP_SERVER_URL=https://limitless.mintlify.app/mcp
```

### 3. Run

```bash
python3 bot.py
```

### 4. Run as a systemd service

Copy `limitless-bot.service` to `/etc/systemd/system/`, update paths as needed, then:

```bash
sudo systemctl enable limitless-bot
sudo systemctl start limitless-bot
```

## Architecture

- **Model**: `gpt-5.4` (OpenAI)
- **Docs search**: Mintlify MCP SSE endpoint (`SearchLimitlessExchange` tool)
- **Tool use**: `tool_choice="auto"` — model decides when to search; static source fallback for predictable topics
- **Source attribution**: top 2 MCP results by relevance, shown as hyperlinks below each response

## Commands

| Command | Description |
|---|---|
| `/start` | Welcome message + topic buttons |
| `/search <query>` | Direct docs search |
| `/help` | Help text |

## Links

- 📚 [Docs](https://docs.limitless.exchange)
- 🌐 [Limitless Exchange](https://limitless.exchange)
- 💬 [Discord](https://discord.com/invite/yb4SscD8RZ)
