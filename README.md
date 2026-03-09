# limitless-docs-bot

Telegram bot for [Limitless Exchange](https://limitless.exchange) documentation. Powered by GPT-5.4 + Mintlify MCP search.

## What it does

- Answers questions about the Limitless API, SDKs, and market mechanics
- Searches live docs via the Mintlify MCP endpoint
- Returns up to 2 relevant doc links per answer
- 30-minute conversation memory per user

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env   # fill in your keys
python3 bot.py
```

## Environment variables

| Variable | Required | Description |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | yes | From @BotFather |
| `OPENAI_API_KEY` | yes | OpenAI API key |
| `MCP_SERVER_URL` | no | Mintlify MCP endpoint (default: `https://limitless.mintlify.app/mcp`) |
| `OPENAI_BASE_URL` | no | Override OpenAI base URL |
