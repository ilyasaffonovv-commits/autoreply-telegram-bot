[Русский](README.ru.md) | **English**

# Telegram Auto-Reply Twin

A local auto-reply bot for your **personal Telegram account**. People write to you in a normal private chat. The bot drafts the answer in your own style and sends it as you, through Telegram Business. Nothing is hosted for you: it runs on your PC.

**No git needed:** [download the latest zip](https://github.com/ilyasaffonovv-commits/autoreply-telegram-bot/releases/latest), unpack, double-click `START.bat` (Windows).

![python](https://img.shields.io/badge/python-3.10%2B-blue) ![deps](https://img.shields.io/badge/dependencies-none-brightgreen) ![license](https://img.shields.io/badge/license-MIT-lightgrey)

> **This is a template, not a service.** There are no keys, tokens or personal data in this repository. You bring your own bot token and your own model.

## Table of contents
- [What it does](#what-it-does)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Teach it your style](#teach-it-your-style)
- [Configuration reference](#configuration-reference)
- [Commands](#commands)
- [Safety behavior](#safety-behavior)
- [Project layout](#project-layout)
- [Data and privacy](#data-and-privacy)
- [Tests](#tests)
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)
- [Limits and known gaps](#limits-and-known-gaps)
- [Disclaimer](#disclaimer)
- [Contributing](#contributing)
- [License](#license)

## What it does
- Answers private chats as you, through the official **Telegram Business** chatbot feature. People see a normal chat, not a bot.
- **Dry run first.** By default it only writes drafts and sends them to you. You switch to live replies yourself.
- **Your style, not a generic bot.** It learns from your exported chats and keeps a short memory per person.
- **Two brains.** Grok (xAI) for better replies, or a local Ollama model for free. If Grok is down, it falls back to the local model.
- **Understands more than text.** Photos, memes and stickers (Grok vision), and voice messages (local Whisper, if installed).
- **Human timing.** A random pause before each reply, and long messages are split like a person would type them.
- **Steps back when you step in.** If you type in a chat yourself, the bot stays silent there for 15 minutes.
- **Knows when to hand over.** Money, passwords and contracts are never answered. The bot pings you instead.
- **Owner-only facts file.** Ask the bot in your own chat ("what is my email?") and it answers from a private file. Other people never see it.
- **Extra "dot" commands** you can type in any chat for fun: dice, coin, rock-paper-scissors, animations, a typing indicator, profile bio rotation and more.
- **Standard library only.** No `pip install` needed.

## How it works
```
private chat -> business_message (text / photo / sticker / voice)
             -> policy checks (owner is typing? sensitive topic? bot question?)
             -> context: per-person memory + similar past replies from your exports
             -> Grok (or local Ollama) writes a draft
             -> critic: removes "AI habits", checks tone, length and language
             -> random delay -> sendMessage(business_connection_id) -> reply in the same chat
```
In dry run, the last step sends the draft to you instead.

## Requirements
| Item | Needed? | Notes |
|---|---|---|
| Windows 10/11 | yes | `START.bat`. Linux and macOS: use `START.sh`. |
| Python 3.10+ | yes | Tick "Add python.exe to PATH" on Windows. |
| Telegram Premium | yes | Telegram Business is a Premium feature. |
| Bot token | yes | Free, from [@BotFather](https://t.me/BotFather). |
| Your Telegram numeric id | yes | Ask [@userinfobot](https://t.me/userinfobot). |
| Grok (xAI) API key | one of two | Paid. Better replies and vision. |
| [Ollama](https://ollama.com) | one of two | Free, local. Simpler replies. |
| ffmpeg | optional | Video thumbnails. |
| Whisper (`whisper-ctranslate2` or `faster-whisper`) | optional | Local voice-to-text. Without it, voice messages are not transcribed. |

## Quick start
**Easiest way.** Double-click **`START.bat`**. On the first run it asks for your bot token and your Telegram id, checks the token, picks the brain (Ollama or Grok), writes `config.json` and starts the bot in safe mode (drafts only). No file editing needed. The manual steps below are for people who prefer them. The questions come in a simple window (`START.bat --console` for text questions). No Python on the PC? START.bat installs it itself with winget (Windows 10/11).

Manual way:
1. Copy `config.example.json` to `config.json`.
2. Open [@BotFather](https://t.me/BotFather), send `/newbot`, copy the token into `telegram_token`.
3. Put your numeric id into `owner_id`.
4. Choose a brain:
   - **Grok:** add `"xai_api_key": "your key"` and set `"llm_primary": "grok"`.
   - **Ollama:** install it, run `ollama pull qwen2.5`, set `ollama_model` to that name.
5. Run it:
   ```
   START.bat
   ```
   Keep the window open. If you close it, the bot stops. (`START.sh` on Linux/macOS.)
6. In Telegram go to **Settings -> Telegram Business -> Chatbots**, pick your bot, and allow it to reply to messages.
7. Send the bot `/status` in a private chat with it. If it answers, you are connected.
8. Ask a friend to write to you. You will get the draft in your bot chat. If it looks right, send `/dryrun off` to go live.

Run with auto-restart: `RUN_SUPERVISED.bat`. Start with Windows: `START_AUTOSTART.bat`. Back up the database: `BACKUP.bat`.

## Teach it your style
Telegram's Bot API cannot read your old private chats, so you export them once:
1. Telegram Desktop -> Settings -> Advanced -> **Export Telegram data**.
2. Format **JSON**, only **personal chats**, no media needed.
3. Put `result.json` into a folder named `import` next to `bot.py` (create it).
4. In the bot chat send `/import`, then `/style` to see what it learned.

After that it keeps learning from the messages you type yourself. Use `/good` and `/bad` on a draft to give feedback. `/persona`, `/tone` and `/mode` shape how it talks to a given person.

## Configuration reference
All keys live in `config.json`. Environment variables override some of them (`TELEGRAM_TOKEN`, `OWNER_ID`, `OLLAMA_URL`, `OLLAMA_MODEL`, `XAI_API_KEY`).

| Key | Default | What it does |
|---|---|---|
| `telegram_token` | `""` | Bot token from @BotFather. |
| `bot_username` | `YourAutoReplyBot` | Your bot's username. |
| `owner_id` | `0` | Your numeric Telegram id. Only you can use the commands. |
| `dry_run` | `true` | Drafts only, sent to you. Set to `false` for live replies (or send `/dryrun off`). |
| `llm_primary` | `local` | `local` (Ollama) or `grok`. |
| `xai_fallback` | `true` | Use Grok when a key is set and the local model fails. |
| `xai_api_key` | `""` | Your xAI key. Never commit it. |
| `xai_model` | `grok-4.5` | Grok model name. |
| `xai_url` | `https://api.x.ai/v1` | xAI endpoint. |
| `ollama_url` | `http://127.0.0.1:11434` | Where Ollama runs. |
| `ollama_model` | `qwen2.5:0.5b` | Local model. Pick a bigger one for better replies. |
| `ollama_timeout_sec` | `180` | Wait limit for the local model. |
| `memory_limit` | `24` | How many recent messages per person go into the prompt. |
| `reply_delay_min` / `reply_delay_max` | `2.0` / `6.5` | Random pause before a reply, in seconds. |
| `takeover_pause_sec` | `900` | Silence after you write in a chat (900 = 15 min). |
| `default_group_mode` | `smart` | Group behavior: `off`, `mention`, `always`, `smart`. |
| `per_chat_min_interval` | `1.05` | Minimum seconds between messages in one chat. |
| `global_per_sec` | `25` | Global send rate cap. |
| `poll_timeout_sec` | `25` | Telegram long-poll timeout. |
| `status_host` / `status_port` | `127.0.0.1` / `8765` | Local status API. Change the port if it is taken. |
| `bot_names` | `["autoreply","owner"]` | Names the bot treats as "someone calls me" in groups. |
| `system_prompt` | built-in | The base instruction for the model. Edit it to change the personality. |
| `db_path` | `data/autoreply.db` | SQLite file location. |
| `voice_cloud` | `false` | If `false`, voice stays local. Toggle with `/voicecloud`. |

## Commands
Send these to the bot in **your own private chat with it**. Only `owner_id` is accepted.

| Command | What it does |
|---|---|
| `/status`, `/connect` | Bot, model, Business connection. |
| `/dryrun on\|off`, `/live` | Drafts only, or live replies. |
| `/auto on\|off` | Global auto-reply switch. |
| `/pause`, `/resume` `<chat_id>` | Pause one chat. |
| `/exclude`, `/include` `<chat_id>` | Remove or add a chat to auto-reply. |
| `/chats`, `/drafts`, `/last`, `/log` | See chats, pending drafts and recent activity. |
| `/stats`, `/model`, `/provider` | Usage, current model, brain switch. |
| `/import`, `/style`, `/good`, `/bad` | Learn from exports and rate drafts. |
| `/persona`, `/tone`, `/mode`, `/twin` | Per-person tone and twin settings. |
| `/facts`, `/note`, `/memory`, `/clear`, `/who`, `/me`, `/id` | Owner facts file, notes and per-person memory. |
| `/voicecloud on\|off` | Allow or block sending voice to a cloud model. |
| `/setowner`, `/help`, `/start` | Setup and help. |

**Dot commands** (type them in any private chat; the bot removes the command and answers): `.coin`, `.dice`, `.rps`, `.ball`, `.love`, `.choose a | b`, `.gpt question`, `.ping`, `.bio text`, `.name First Last`, animations (`.hearts`, `.moon`, `.clock`, `.bomb`), typing indicators and a few joke commands. Send `.help` to list them all. Use the repeat command (`.спам`) responsibly: people may find it annoying.

## Safety behavior
- **Dry run by default.** Nothing reaches other people until you switch it off.
- **Owner takeover.** When you write in a chat, the bot is silent there for `takeover_pause_sec`.
- **Sensitive topics are not answered.** Money, passwords, contracts and similar requests are marked for you and left without an auto-reply.
- **"Are you a bot?"** If someone sincerely asks, the bot goes quiet in that chat for 30 minutes and notifies you. Playful teasing gets a neutral reply. The bot does not claim to be human and does not deny being a bot.
- **Owner facts stay private.** The facts file is read only for you, never shown to other people or groups (see `tests/test_ownerkb.py`).
- **Secrets are redacted.** Bot tokens and API keys that appear in text are replaced with `[redacted]` (`autoreply/secrets.py`).
- **Single instance.** A lock file prevents two copies running at once.

## Project layout
```
bot.py, start.py        entry points
START.bat / START.sh    launchers (checks Python, Ollama, ffmpeg, port, database)
RUN_SUPERVISED.bat      restart on crash
autoreply/
  config.py             defaults, config.json and environment loading
  telegram_api.py       thin Bot API client (standard library only)
  engine.py             main loop: updates -> decision -> reply
  business.py           Business messages, tone rules, reply cleanup
  policy.py             when to answer in groups and private chats
  llm.py                Ollama and Grok clients with retry and fallback
  critic.py             removes AI-sounding habits, checks language and length
  style.py, fewshot.py  style profile and example replies
  memory.py, storage.py per-person memory and SQLite storage
  import_tg.py          Telegram export importer
  media.py, photos.py   photo, sticker, voice and video handling
  ownerkb.py            owner-only facts search (no network, no model)
  dotcmds.py            fun "dot" commands
  twin/                 the "twin": profiles, retrieval, decision, evaluation, replay
tests/                  unit and integration tests
```

## Data and privacy
- All data stays in `data/` on your PC (SQLite: per-person memory, drafts, Business connection). Nothing is uploaded except the text sent to the model you choose.
- With **Ollama** nothing leaves your machine. With **Grok**, the message text (and photos you send it) goes to xAI's API. Read their terms.
- Voice messages are not sent to the cloud unless you enable `voice_cloud`.
- `.gitignore` already excludes `config.json`, `data/`, `import/`, `private/` and logs. **Never publish `config.json`.**

## Tests
```
python -m unittest discover -s tests -t . -v
```
The suite has about 500 tests and finishes in roughly four minutes. No network access is needed.

## Troubleshooting
| Problem | What to check |
|---|---|
| The window closes at once | Python is not found. Reinstall it and tick "Add python.exe to PATH". |
| `/status` gets no answer | Wrong `telegram_token`, or a second copy is running. Check the console output. |
| The bot is silent in other chats | The bot is not connected in Telegram Business, or it lacks the "reply to messages" right. |
| People get no reply, you get drafts | `dry_run` is still `true`. Send `/dryrun off`. |
| Port 8765 is busy | Another copy runs. Close it or change `status_port`. |
| Replies are empty or odd | Ollama is not running, the model is not pulled, or the Grok key is missing. Run `ollama list`. |
| Replies are too formal | Run `/import` with your chat export, then `/style`. |
| Voice messages are ignored | Install Whisper and ffmpeg. |

## FAQ
**Do I need Telegram Premium?** Yes. Business chatbots are a Premium feature.
**Will people know it's a bot?** The chat looks like a normal chat. The bot never claims to be human, and goes quiet if someone seriously asks.
**Is it free?** The code is. Ollama is free. Grok is paid by xAI.
**Can it work in groups?** Yes, with `default_group_mode` (`off`, `mention`, `always`, `smart`).
**Can I change the language?** The style comes from your chats, so it follows your language. The built-in rules and the dot commands are tuned for Russian; edit `system_prompt` and the strings in `autoreply/` for another language.

## Limits and known gaps
- The built-in tone rules and dot commands were written for Russian chats.
- Quality depends on the model. A 0.5B local model gives weak replies. Use a larger one or Grok.
- Telegram's Bot API cannot read your history, so style learning needs the manual export.
- Not tested on Linux or macOS in this release.

## Disclaimer
You are responsible for what the bot writes in your name. Start with `dry_run` on. Check Telegram's terms for bots and Business, and the law where you live. The software is provided as is, without warranty. Use at your own risk.

## Contributing
Issues and pull requests are welcome. Please do not include real chats, tokens or personal data in issues. Run the test suite before sending a pull request.

## License
MIT. See [LICENSE](LICENSE).
