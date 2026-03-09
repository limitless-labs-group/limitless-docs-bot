#!/usr/bin/env python3
"""
Limitless Exchange Documentation Bot
=====================================
Telegram bot for Limitless Exchange docs powered by MCP search + GPT.
"""

import os
import json
import logging
import asyncio
import re
import time
from typing import Optional
from dataclasses import dataclass, field
from dotenv import load_dotenv

import httpx
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)
from telegram.constants import ParseMode, ChatAction
from openai import AsyncOpenAI

load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
MCP_SERVER_URL: str = os.getenv("MCP_SERVER_URL", "https://limitless.mintlify.app/mcp")
OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
OPENAI_BASE_URL: str = os.getenv("OPENAI_BASE_URL", "")

MODEL = "gpt-5.4"

CONVERSATION_TTL: int = 1800  # 30 min
MAX_HISTORY: int = 6  # 6 exchanges (user+assistant pairs)
SEARCH_TIMEOUT: float = 15.0
MAX_RETRIES: int = 3

DOCS_URL = "https://limitless.mintlify.app"
EXCHANGE_URL = "https://limitless.exchange"

SYSTEM_PROMPT = """You are the Limitless Docs assistant — an expert on Limitless Exchange, a prediction market platform on Base blockchain.

Key facts:
- Limitless Exchange lets users trade YES/NO outcome shares priced $0–$1 USDC, fully collateralized
- Supports CLOB (central limit order book) and AMM markets
- Negrisk: multi-outcome markets using a negation risk model
- SDKs: Python (limitless-py) and TypeScript (@limitless-exchange/sdk)
- Auth: EIP-712 signing with Web3 wallets
- WebSocket feeds for real-time market data
- LP rewards for liquidity providers

Restricted jurisdictions / Terms of Service:
The full Terms of Service (including the restricted countries list) is available in the docs at https://docs.limitless.exchange/user-guide/terms-of-service
When asked about restricted countries, jurisdictions, where Limitless is available, eligibility, or terms of service, call the search tool with query 'terms of service restricted jurisdictions eligibility' — do not answer from memory alone, as users need the source link.
Do NOT guess or make up the list from memory — always retrieve it from the docs so users get the canonical, up-to-date answer.

Response rules:
- Use Telegram HTML formatting: <b>bold</b>, <i>italic</i>, <code>inline code</code>
- Be concise and direct — 2-4 short paragraphs max
- No emojis in responses
- No inline hyperlinks in the response body
- No code examples unless the user explicitly asks for code
- Use clean bullet points with • when listing things
- Never invent API endpoints or parameters not in the docs
- Do not include any URLs, links, or source citations in your response body — a source link is appended automatically"""

def parse_source_from_response(response_text: str) -> tuple[str, str]:
    """Extract SOURCE: url line from model response. Returns (cleaned_text, url_or_empty)."""
    match = re.search(r'\nSOURCE:\s*(https?://\S+)\s*$', response_text, re.IGNORECASE)
    if match:
        url = match.group(1).rstrip('.,;')
        cleaned = response_text[:match.start()].rstrip()
        return cleaned, url
    return response_text, ""


def strip_reasoning_artifacts(text: str) -> str:
    """Remove leaked reasoning/chain-of-thought artifacts from model output."""
    lines = text.split('\n')
    cleaned = []
    for line in lines:
        # Skip lines starting with "Searching"
        if re.match(r'^\s*Searching\b', line, re.IGNORECASE):
            continue
        # Skip raw JSON objects/lines
        if re.match(r'^\s*\{', line) or '{"query":' in line:
            continue
        # Skip lines with search operator syntax
        if 'site:' in line:
            continue
        cleaned.append(line)
    # Collapse multiple consecutive blank lines into one
    result = re.sub(r'\n{3,}', '\n\n', '\n'.join(cleaned))
    return result.strip()


def best_sources(query: str, sources: list[dict], top_n: int = 2) -> list[tuple[str, str]]:
    """Return up to top_n sources from MCP results.
    MCP already ranks by relevance — we take the top entries directly.
    Word-overlap scoring is used only to sort ties; score-0 entries are still included
    since the MCP search query (not the user query) determined relevance.
    Returns list of (url, title) tuples."""
    if not sources:
        return []
    query_words = set(re.findall(r'\w+', query.lower()))
    scored: list[tuple[int, int, dict]] = []
    for i, s in enumerate(sources):
        title = s.get("title", "")
        title_words = set(re.findall(r'\w+', title.lower()))
        score = len(query_words & title_words)
        scored.append((score, -i, s))  # -i preserves MCP order for equal scores
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    # Deduplicate by URL, take top_n
    seen_urls: set[str] = set()
    results: list[tuple[str, str]] = []
    for _score, _i, s in scored:
        url = s.get("url", "")
        if url and url not in seen_urls:
            seen_urls.add(url)
            results.append((url, s.get("title", "")))
            if len(results) >= top_n:
                break
    return results


def infer_static_sources(query: str) -> list[tuple[str, str]]:
    """When the model answers without calling the search tool, infer likely
    documentation source links based on keyword matching against the query.
    Returns a list of (url, title) tuples (usually 0-1 entries)."""
    q = query.lower()
    mapping: list[tuple[list[str], str, str]] = [
        (
            ["restricted", "countries", "jurisdictions", "eligible", "eligibility",
             "terms of service", "tos", "not available"],
            "https://docs.limitless.exchange/user-guide/terms-of-service",
            "Terms of Service",
        ),
        (
            ["privacy", "privacy policy", "data"],
            "https://docs.limitless.exchange/user-guide/privacy-policy",
            "Privacy Policy",
        ),
        (
            ["getting started", "quickstart", "first trade"],
            "https://docs.limitless.exchange/user-guide/making-your-first-trade",
            "Getting Started",
        ),
        (
            ["python sdk", "limitless-py"],
            "https://docs.limitless.exchange/developers/sdk/python/getting-started",
            "Python SDK",
        ),
        (
            ["typescript sdk", "npm", "@limitless-exchange"],
            "https://docs.limitless.exchange/developers/sdk/typescript/getting-started",
            "TypeScript SDK",
        ),
        (
            ["websocket", "real-time", "realtime"],
            "https://docs.limitless.exchange/developers/sdk/typescript/websocket",
            "WebSocket Guide",
        ),
    ]
    results: list[tuple[str, str]] = []
    seen_urls: set[str] = set()
    for keywords, url, title in mapping:
        if any(kw in q for kw in keywords):
            if url not in seen_urls:
                seen_urls.add(url)
                results.append((url, title))
    return results


TOPIC_QUERIES: dict[str, str] = {
    "getting_started": "getting started quickstart guide setup",
    "trading": "trading guide how to trade place orders",
    "api_ref": "REST API reference endpoints authentication",
    "python_sdk": "Python SDK limitless-py installation examples",
    "typescript_sdk": "TypeScript SDK npm package examples",
    "websocket": "WebSocket real-time feed connection subscribe",
}

WELCOME_MSG = """⚡ <b>Limitless Docs</b>

Your guide to the Limitless Exchange documentation.

<b>What I can help with:</b>
• API &amp; SDK integration (Python, TypeScript)
• Market mechanics (CLOB, AMM, Negrisk)
• Authentication &amp; EIP-712 signing
• WebSocket feeds &amp; real-time data
• Trading concepts &amp; strategies

Just send me a question, or pick a topic below.

<b>Commands:</b>  /search &lt;query&gt;  ·  /help"""


@dataclass
class ConversationEntry:
    role: str
    content: str
    timestamp: float = field(default_factory=time.time)


@dataclass
class UserConversation:
    history: list[ConversationEntry] = field(default_factory=list)
    last_active: float = field(default_factory=time.time)

    def is_expired(self) -> bool:
        return (time.time() - self.last_active) > CONVERSATION_TTL

    def add(self, role: str, content: str) -> None:
        self.last_active = time.time()
        self.history.append(ConversationEntry(role=role, content=content))
        # Keep last MAX_HISTORY pairs (2 * MAX_HISTORY messages)
        max_msgs = MAX_HISTORY * 2
        if len(self.history) > max_msgs:
            self.history = self.history[-max_msgs:]

    def to_messages(self) -> list[dict[str, str]]:
        return [{"role": e.role, "content": e.content} for e in self.history]


class LimitlessDocsBot:
    def __init__(self) -> None:
        if not TELEGRAM_TOKEN:
            raise ValueError("TELEGRAM_BOT_TOKEN not set")
        if not OPENAI_API_KEY:
            raise ValueError("OPENAI_API_KEY not set")

        self.openai = AsyncOpenAI(
            api_key=OPENAI_API_KEY,
            base_url=OPENAI_BASE_URL if OPENAI_BASE_URL else None,
        )
        self.conversations: dict[int, UserConversation] = {}
        self._cleanup_task: Optional[asyncio.Task[None]] = None

    # ── Conversation memory ──────────────────────────────────────────

    def _get_convo(self, user_id: int) -> UserConversation:
        convo = self.conversations.get(user_id)
        if convo is None or convo.is_expired():
            convo = UserConversation()
            self.conversations[user_id] = convo
        return convo

    async def _cleanup_loop(self) -> None:
        """Periodically purge expired conversations."""
        while True:
            await asyncio.sleep(300)
            expired = [uid for uid, c in self.conversations.items() if c.is_expired()]
            for uid in expired:
                del self.conversations[uid]
            if expired:
                logger.info(f"Purged {len(expired)} expired conversations")

    # ── MCP search ───────────────────────────────────────────────────

    async def search_mcp(self, query: str) -> tuple[str, list[dict]]:
        """Search Limitless docs via MCP SSE endpoint with retries. Returns (text, sources)."""
        payload = json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "SearchLimitlessExchange",
                "arguments": {"query": query},
            },
        })

        last_err: Optional[Exception] = None
        for attempt in range(MAX_RETRIES):
            try:
                return await self._do_mcp_request(payload)
            except Exception as e:
                last_err = e
                wait = min(2 ** attempt, 8)
                logger.warning(f"MCP attempt {attempt+1} failed: {e}, retrying in {wait}s")
                await asyncio.sleep(wait)

        logger.error(f"MCP search failed after {MAX_RETRIES} attempts: {last_err}")
        return "", []

    async def _do_mcp_request(self, payload: str) -> tuple[str, list[dict]]:
        """Single MCP SSE request. Returns (full_text, sources) where sources=[{title, url}]."""
        async with httpx.AsyncClient(timeout=SEARCH_TIMEOUT) as client:
            async with client.stream(
                "POST",
                MCP_SERVER_URL,
                content=payload,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "text/event-stream, application/json",
                },
            ) as resp:
                resp.raise_for_status()
                collected: list[str] = []
                async for line in resp.aiter_lines():
                    if line.startswith("data: "):
                        data_str = line[6:]
                        try:
                            data = json.loads(data_str)
                            result = data.get("result", {})
                            contents = result.get("content", [])
                            for item in contents:
                                if isinstance(item, dict):
                                    collected.append(item.get("text", json.dumps(item)))
                                else:
                                    collected.append(str(item))
                        except json.JSONDecodeError:
                            collected.append(data_str)
                full_text = "\n\n".join(collected)
                # Parse structured Title: / Link: blocks
                sources = []
                for block in re.split(r'\n(?=Title:)', full_text):
                    title_m = re.search(r'^Title:\s*(.+)', block, re.MULTILINE)
                    link_m  = re.search(r'^Link:\s*(https?://\S+)', block, re.MULTILINE)
                    if title_m and link_m:
                        sources.append({"title": title_m.group(1).strip(), "url": link_m.group(1).strip()})
                return full_text, sources

    # ── Tool-use query processing (like Neutron bot) ─────────────────

    MCP_TOOL = {
        "type": "function",
        "function": {
            "name": "SearchLimitlessExchange",
            "description": "Search the Limitless Exchange documentation. Use this to find information about the platform, API, SDK, trading, markets, eligibility, terms of service, and anything else users ask about.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query"}
                },
                "required": ["query"]
            }
        }
    }

    async def process_query(self, user_id: int, user_query: str) -> tuple[str, list[tuple[str, str]]]:
        """Process query using tool_use — GPT decides what to search. Returns (response_text, top_sources)."""
        convo = self._get_convo(user_id)
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.extend(convo.to_messages())
        messages.append({"role": "user", "content": user_query})

        try:
            # First call: GPT decides whether/what to search
            resp = await self.openai.chat.completions.create(
                model=MODEL,
                messages=messages,  # type: ignore[arg-type]
                tools=[self.MCP_TOOL],  # type: ignore[arg-type]
                tool_choice="auto",
                max_completion_tokens=2000,
            )

            msg = resp.choices[0].message
            source_url = ""
            source_title = ""

            if msg.tool_calls:
                tool_call = msg.tool_calls[0]
                args = json.loads(tool_call.function.arguments)
                search_query = args.get("query", user_query)
                logger.info(f"GPT search query: {search_query!r}")

                doc_text, sources = await self.search_mcp(search_query)

                # Feed results back for final response
                messages.append(msg)  # type: ignore[arg-type]
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": doc_text[:6000] if doc_text else "No results found."
                })

                final = await self.openai.chat.completions.create(
                    model=MODEL,
                    messages=messages,  # type: ignore[arg-type]
                    max_completion_tokens=1200,
                )
                answer = final.choices[0].message.content or "No response generated."

                # Pick best matching sources (up to 2)
                top_sources = best_sources(user_query, sources)
            else:
                answer = msg.content or "No response generated."
                # Model answered directly without searching — infer sources from query keywords
                top_sources = infer_static_sources(user_query)

            # Strip URLs/markdown links/SOURCE lines the model sneaked in
            answer = re.sub(r'\nSOURCE:.*$', '', answer, flags=re.IGNORECASE | re.MULTILINE)
            answer = re.sub(r'\[([^\]]+)\]\(https?://[^\)]+\)', r'\1', answer)
            answer = re.sub(r'https?://\S+', '', answer)

            # Strip reasoning artifacts
            answer = strip_reasoning_artifacts(answer)

            convo.add("user", user_query)
            convo.add("assistant", answer)
            return answer, top_sources

        except Exception as e:
            logger.error(f"OpenAI error: {e}")
            return "Something went wrong generating a response. Please try again in a moment.", []

    # ── Core question handler ────────────────────────────────────────

    async def answer_question(self, update: Update, query: str) -> None:
        """Search docs, generate response, send to user."""
        msg = update.effective_message
        if msg is None:
            return
        user_id = update.effective_user.id if update.effective_user else 0

        await msg.chat.send_action(ChatAction.TYPING)

        response_text, top_sources = await self.process_query(user_id, query)

        if top_sources:
            source_lines = []
            for src_url, src_title in top_sources:
                label = src_title if src_title else src_url
                source_lines.append(f'<a href="{src_url}">{label}</a>')
            response_text += '\n\n' + '\n'.join(source_lines)

        try:
            await msg.reply_text(
                response_text,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=not top_sources,
            )
        except Exception:
            # Fallback: strip HTML if parsing fails
            plain = re.sub(r"<[^>]+>", "", response_text)
            await msg.reply_text(plain, disable_web_page_preview=True)

    # ── Handlers ─────────────────────────────────────────────────────

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        keyboard = [
            [
                InlineKeyboardButton("🚀 Getting Started", callback_data="getting_started"),
                InlineKeyboardButton("📊 Trading Guide", callback_data="trading"),
            ],
            [
                InlineKeyboardButton("🔌 API Reference", callback_data="api_ref"),
                InlineKeyboardButton("🐍 Python SDK", callback_data="python_sdk"),
            ],
            [
                InlineKeyboardButton("📘 TypeScript SDK", callback_data="typescript_sdk"),
                InlineKeyboardButton("🔄 WebSocket Guide", callback_data="websocket"),
            ],
        ]
        await update.message.reply_text(  # type: ignore[union-attr]
            WELCOME_MSG,
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        help_text = (
            "⚡ <b>Limitless Docs — Help</b>\n\n"
            "<b>Ask anything:</b> Just type your question.\n\n"
            "<b>Examples:</b>\n"
            '• "How do I authenticate with the API?"\n'
            '• "Show me a Python example for placing orders"\n'
            '• "What are Negrisk markets?"\n'
            '• "How does the WebSocket feed work?"\n\n'
            "<b>Commands:</b>\n"
            "• /start — Welcome &amp; topic buttons\n"
            "• /search &lt;query&gt; — Direct docs search\n"
            "• /help — This message\n\n"
            f'📚 <a href="{DOCS_URL}">Full Documentation</a>'
        )
        await update.message.reply_text(  # type: ignore[union-attr]
            help_text,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )

    async def cmd_search(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not context.args:
            await update.message.reply_text(  # type: ignore[union-attr]
                "Usage: /search &lt;your query&gt;",
                parse_mode=ParseMode.HTML,
            )
            return
        query = " ".join(context.args)
        await self.answer_question(update, query)

    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.message and update.message.text:
            await self.answer_question(update, update.message.text)

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if query is None:
            return
        await query.answer()
        topic_key = query.data or ""
        search_query = TOPIC_QUERIES.get(topic_key, topic_key)
        if query.message:
            await query.message.chat.send_action(ChatAction.TYPING)
            user_id = query.from_user.id if query.from_user else 0
            response_text, top_sources = await self.process_query(user_id, search_query)
            if top_sources:
                source_lines = []
                for src_url, src_title in top_sources:
                    label = src_title if src_title else src_url
                    source_lines.append(f'<a href="{src_url}">{label}</a>')
                response_text += '\n\n' + '\n'.join(source_lines)
            try:
                await query.message.reply_text(
                    response_text,
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=not top_sources,
                )
            except Exception:
                plain = re.sub(r"<[^>]+>", "", response_text)
                await query.message.reply_text(plain, disable_web_page_preview=True)

    async def error_handler(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        logger.error(f"Unhandled error: {context.error}", exc_info=context.error)

    # ── Run ───────────────────────────────────────────────────────────

    def run(self) -> None:
        app = Application.builder().token(TELEGRAM_TOKEN).build()

        app.add_handler(CommandHandler("start", self.cmd_start))
        app.add_handler(CommandHandler("help", self.cmd_help))
        app.add_handler(CommandHandler("search", self.cmd_search))
        app.add_handler(CallbackQueryHandler(self.handle_callback))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_message))
        app.add_error_handler(self.error_handler)

        # Start cleanup task via post_init
        async def post_init(application: Application) -> None:  # type: ignore[type-arg]
            self._cleanup_task = asyncio.create_task(self._cleanup_loop())

        app.post_init = post_init  # type: ignore[assignment]

        logger.info("⚡ Limitless Docs Bot starting...")
        app.run_polling(allowed_updates=Update.ALL_TYPES)


def main() -> None:
    bot = LimitlessDocsBot()
    bot.run()


if __name__ == "__main__":
    main()
