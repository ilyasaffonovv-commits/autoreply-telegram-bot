[Русский](README.ru.md) | **English**

# Auto-reply for your personal Telegram

## What it is
This bot answers messages in your private chats **as you**. You connect it with Telegram Business, so people see a normal chat, not a bot.

Why: when you are busy or asleep, your chats don't go cold. The bot writes in your style and learns from your old chats.

This is a template, not a service. It runs on your own computer. Your messages are not uploaded anywhere.

## What you need
- Windows (Linux and Mac work too, with `START.sh`).
- Python 3.10 or newer. Get it from python.org and tick **Add python.exe to PATH**.
- Telegram **Premium** (Business needs it).
- A bot from @BotFather (free).
- A brain for the replies, one of these:
  - a Grok (xAI) key: paid, better replies;
  - or Ollama (ollama.com): free, runs on your PC, simpler replies.

You don't need to install any packages. The bot uses standard Python.

## How to run it
1. Copy `config.example.json` to `config.json`.
2. In Telegram, open @BotFather, send `/newbot`, and copy the token. Paste it into `config.json` as `telegram_token`.
3. Find your numeric id (message @userinfobot). Put it in `owner_id`.
4. If you use Grok: add `"xai_api_key": "your key"` to `config.json` and set `"llm_primary": "grok"`.
   If you use Ollama: install it, run `ollama pull qwen2.5`, and put that model name in `ollama_model`.
5. Double-click `START.bat`. Keep the window open. If you close it, the bot stops.
6. In Telegram: Settings → Telegram Business → Chatbots. Pick your bot and allow it to reply to messages.
7. Send the bot `/status` in a private chat. If it answers, you are connected.

At first the bot is in **dry run** mode (`dry_run`). It writes a reply and sends it only to you. Nobody else sees it. Read a few. If they look good, send the bot `/dryrun off` and it starts replying to people.

## Teach it your style
The bot can't see your old chats. You export them.

1. Telegram Desktop → Settings → Advanced → Export Telegram data.
2. Format JSON, personal chats only.
3. Put `result.json` into a folder named `import` next to `bot.py` (create it if it is missing).
4. Send the bot `/import`, then `/style`.

After that it keeps learning whenever you type to people yourself.

## Commands (send them to the bot in a private chat)
| Command | What it does |
|---|---|
| `/status` | Shows if everything is connected |
| `/dryrun on` or `/dryrun off` | Drafts only, or live replies |
| `/auto on` or `/auto off` | Turn auto-reply on or off everywhere |
| `/pause`, `/resume` `<chat id>` | Pause one chat |
| `/exclude`, `/include` `<chat id>` | Remove a chat from auto-reply, or add it back |
| `/chats`, `/drafts`, `/stats`, `/model` | See what is going on |

What it does on its own:
- If you write to someone yourself, the bot stays quiet in that chat for 15 minutes.
- It does not answer about money, passwords or contracts. It calls you instead.
- If someone sincerely asks "are you a bot?", it goes quiet for 30 minutes and tells you.

## Change it for yourself
Everything is in `config.json`:
- `reply_delay_min`, `reply_delay_max`: pause before a reply, in seconds, so it doesn't answer instantly.
- `takeover_pause_sec`: how long to stay quiet after you write (900 = 15 minutes).
- `ollama_model`: which local model to use.
- `status_port`: change it if 8765 is taken.

You can put facts about yourself (city, age, email) in `private/ФАКТЫ_ОБО_МНЕ.md`. The bot shows them only to you. The `private` folder is in `.gitignore`, so it never goes to GitHub.

## If it doesn't work
- **The window closes at once.** Python is missing. Reinstall it and tick Add to PATH.
- **The bot is silent in Telegram.** Check that you connected it in Telegram Business and allowed replies. Send `/status`.
- **People don't get replies.** `dry_run` is probably still on. Send `/dryrun off`.
- **Port error.** Another copy of the bot is running, or the port is taken. Close the extra window or change `status_port`.
- **Empty or odd replies.** Ollama is not running, or the Grok key is missing. Start Ollama and send `/status` again.

## Tests and restart
- Tests: `python -m unittest discover -s tests -v`
- `RUN_SUPERVISED.bat`: starts the bot and restarts it if it crashes.

## Good to know
- You are responsible for what the bot writes in your name. Keep `dry_run` on at first.
- Read Telegram's rules for bots and Business. Use it at your own risk.
- Never publish `config.json`. It holds your token and keys.
