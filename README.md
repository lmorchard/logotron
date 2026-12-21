# logotron

![LogoTron robotic turtle avatar](assets/avatar.png)

A Mastodon / GoToSocial bot that executes Logo turtle-graphics programs in a sandboxed headless [`jslogo`](https://github.com/inexorabletash/jslogo) renderer and replies with an MP4 animation.

## Architecture

- **Python (`uv`)**: Mastodon streaming + startup catch-up polling, SQLite persistence (`processed_notifications`, `submissions`, `bot_posts`), relaxed post parser, CLI tools, and optional periodic LLM demo/riff generator.
- **Node.js + `jslogo` + `@napi-rs/canvas` + `ffmpeg`**: Runs each Logo submission in an isolated secret-free subprocess (`env` stripped of Mastodon/LLM tokens) with step/execution/time limits, two-pass deterministic pacing, dark canvas default (`#161822`), and pipes raw RGBA frames directly into `ffmpeg` for H.264 MP4 encoding.
- **Single-container Compose stack**: No X11/Xvfb, no Docker-in-Docker, no `docker.sock`.

## Mastodon Post Format

Mention the bot (`public` or `unlisted`) with:
- `#logo` (case-insensitive) anywhere in the post, **or** a fenced ```` ```logo ```` code block.
- Optional title via Content Warning (`spoiler_text`) or a leading `; Title` Logo comment.
- Code can be inside a fenced ```` ``` ```` block or inline after/before `#logo`.
- If Logo parsing or execution fails, the bot replies in-thread with the error message.

## Local Development (`uv`)

Prerequisites: Python 3.12+, [`uv`](https://docs.astral.sh/uv/), Node.js 20+, and `ffmpeg`.

```sh
uv sync
npm install
cp .env.example .env
uv run logotron auth --url https://gts.lmorchard.com --write-env .env
uv run logotron check
```

Set `LOGOTRON_STREAM_MODE=auto` (the default) to automatically pick WebSocket streaming on GoToSocial (`wss://...`) or SSE streaming on Mastodon, with `poll` as an explicit fallback.

### Manual / Offline Trial Commands

Run the renderer or the full bot pipeline locally without touching Mastodon:

```sh
# Render a .logo file directly to MP4
uv run logotron render examples/randomwalk.logo -o out/randomwalk.mp4

# Simulate a full Mastodon mention (parsing, rendering, SQLite tracking, reply preview)
uv run logotron simulate --text "@logotron #logo repeat 5 [ fd 120 rt 144 ]" --cw "Five-Point Star" -o out/star.mp4

# Generate + render + judge a multi-candidate PNG tournament (dry-run; add --post to publish)
uv run logotron demo --candidates 4 --keep-candidates out/trial --db :memory: -o out/demo.mp4
uv run logotron demo --riff -o out/riff.mp4

# Run just the VLM judge & post-render captioner standalone on any PNG renders
uv run logotron judge out/trial/cand_*.png --vision-model google/gemini-4-hydrogen --prompt my-rubric.txt

# One-shot Mastodon poll (dry-run or live)
uv run logotron poll --dry-run

# Inspect tracked bot_posts engagement, lineages, and seed_pool (add --sync to refresh from Fediverse)
uv run logotron stats --sync

# Run tests
uv run pytest
```

## Container Deployment

```sh
cp .env.example .env
# Fill in LOGOTRON_API_BASE_URL, LOGOTRON_ACCESS_TOKEN (and optional LOGOTRON_LLM_*)
docker compose up -d --build
```

You can also run manual trial commands inside the container image:

```sh
docker compose run --rm -v "$PWD/examples:/examples:ro" -v "$PWD/out:/app/out" logotron render /examples/petals.logo -o /app/out/petals.mp4
```

## License

MIT License — see [LICENSE](LICENSE). Vendored `jslogo` code in `logotron/renderer/vendor/jslogo/` retains its upstream license in [`LICENSE.md`](logotron/renderer/vendor/jslogo/LICENSE.md).
