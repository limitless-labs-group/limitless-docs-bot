# Limitless Docs Bot

Telegram bot for the [Limitless Exchange](https://limitless.exchange) documentation, powered by GPT-5.4 + Mintlify MCP search.

## Features

- Answers questions about the Limitless API, SDKs, market mechanics, and terms
- Searches live documentation via [Mintlify MCP](https://limitless.mintlify.app/mcp)
- Returns up to 2 relevant doc page links per answer
- Conversation memory (30 min TTL)
- Topic shortcut buttons on /start

## Setup

1. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

2. **Configure environment**
   ```bash
   cp .env.example .env
   # Fill in TELEGRAM_BOT_TOKEN and OPENAI_API_KEY
   ```

3. **Run**
   ```bash
   python3 bot.py
   ```

## Running as a systemd service

See `limitless-bot.service` for an example unit file.

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | ✅ | Telegram bot token from @BotFather |
| `OPENAI_API_KEY` | ✅ | OpenAI API key |
| `MCP_SERVER_URL` | optional | Mintlify MCP endpoint (default: `https://limitless.mintlify.app/mcp`) |
| `OPENAI_BASE_URL` | optional | Override OpenAI base URL |

## Model

Uses `gpt-5.4` for both tool-call routing and response generation.
