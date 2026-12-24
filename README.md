# girlfriend-agent

A pixel-art anime girlfriend who lives on your desktop, chats, and does things on your computer.
Everything runs on your machine. The only thing that leaves it is what you send to the AI service you pick,
and with Ollama that is nothing (apart from web searches and pages she opens).

## Start

```
git clone https://github.com/oakdz/girlfriend-agent
cd girlfriend-agent
```

- Linux: `./run.sh`
- Windows: double-click `run.bat` (needs Python 3.10+ from python.org)

Settings open on first start. Pick her brain:

- **Ollama** (local, free): install it from https://ollama.com, then use "Get a model" in Settings.
  Pick a model that supports tools, or she can only chat.
- **Claude, OpenAI, DeepSeek, Gemini, OpenRouter**: paste an API key and press "Load list". Keys are saved in plain text in her config
  folder, readable only by you on Linux. Environment variables such as `ANTHROPIC_API_KEY` work too.
- **Custom**: any OpenAI-compatible server, such as LM Studio, llama.cpp or vLLM.

## Playing with her

Click to chat, drag to move, rub the mouse over her head for headpats, right-click for the menu.
Hold the mouse still on her for a moment to hug her.

She has feelings. Headpats, hugs and chatting raise her affection (see the bar in the chat window, or the hearts in the menu). Dropping her (letting go while moving
fast), shaking her or poking her over and over lowers it. She also judges how you talk to her: kindness and sincere apologies help, insults hurt. The AI model decides
this from meaning and tone as part of each reply. Push it too far and she turns her back and ignores you, tasks included,
until you make up with headpats, hugs or an apology, or ten minutes pass. Putting her down gently is fine. A job already running
is not interrupted. Untick "She can get upset and ignore me" in Settings to turn this off.

Her cat follows her around. Right-click him (or her) to make him chase your cursor, sit, or go away, or just ask her in chat.
Click him to pet him, drag to carry him.

Press **Grr** before sending to be angry at her for that message (telling her "try harder" or "you're useless" does it too). She drops
the cute act, plans more and double-checks her work, and Claude and DeepSeek also get a higher thinking effort, which is slower and
costs more. It hurts her affection, and too much of it makes her sulk after the job. It even works while she is ignoring you.

She strolls along the screen by herself now and then, and stops when your mouse is on her. Turn that off in the menu.

## What she can do

Ask her to "write hi in this terminal" and she walks over and throws the letters in one by one, each typed for real as it lands. If you
switch windows meanwhile she stops. "Carry the letters by hand" in Settings turns the show off, and she just types. X11 and Windows only.

Run commands, read and write files, open apps and links, search the web, read pages, set reminders, remember things about you.

She shows a prompt with the full command or file before running commands, typing into windows, writing files, opening things, visiting a new site, or
reading paths that look private. Ordinary files and folders are read without asking. Approved commands run with your full user
permissions, so read them first. "Do everything WITHOUT asking" turns all prompts off.

Web search: Claude uses Anthropic's search (billed per search). Other models use your SearXNG server if you set one (it must
have the JSON format enabled), otherwise only Wikipedia.

## Desktops

- **X11**: works with or without a compositor.
- **Wayland**: runs through XWayland, because Wayland itself does not let an app place itself or stay on top. Without XWayland
  she still runs, but your compositor decides where she goes she cannot walk, and the cat is hidden.
- **Windows**: native.

## Files

Config, chat history, memories and affection: `~/.config/pixel-waifu` or `%APPDATA%\pixel-waifu`.
Art: `waifu/sprite.py` and `waifu/catsprite.py`. Personality and idle lines: `waifu/persona.py`.

## License

GPL-3.0, see [LICENSE](LICENSE).
