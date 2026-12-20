from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from .bot import Bot
from .config import Config
from .logging import setup_logging
from .logo_runner import RENDER_SCRIPT, LogoRunner
from .storage import Storage


def _read_text_arg(text: str | None, file_path: str | None) -> str:
    if text is not None:
        return text
    if file_path == "-":
        return sys.stdin.read()
    if file_path is not None:
        return Path(file_path).read_text(encoding="utf-8")
    raise SystemExit("Provide either --text or --file (use '-' for stdin)")


def _cmd_check(config: Config) -> int:
    node_path = shutil.which(config.node_bin)
    ffmpeg_path = shutil.which(config.ffmpeg_bin)
    node_ok = False
    canvas_ok = False
    if node_path:
        try:
            res = subprocess.run(
                [node_path, "-e", "import('@napi-rs/canvas').then(() => process.exit(0)).catch(() => process.exit(1))"],
                cwd=str(RENDER_SCRIPT.parent.parent.parent),
                capture_output=True,
                timeout=10,
                check=False,
            )
            node_ok = True
            canvas_ok = res.returncode == 0
        except (OSError, subprocess.SubprocessError):
            node_ok = True

    info = {
        "node_bin": node_path or f"MISSING ({config.node_bin})",
        "node_ok": node_ok,
        "napi_canvas_ok": canvas_ok,
        "ffmpeg_bin": ffmpeg_path or f"MISSING ({config.ffmpeg_bin})",
        "render_script_exists": RENDER_SCRIPT.is_file(),
        "mastodon_configured": config.mastodon_configured,
        "llm_configured": config.llm_configured,
        "demo_enabled": config.demo_enabled,
        "db_path": config.db_path,
        "bg_color": config.bg_color,
        "fg_color": config.fg_color,
    }
    print(json.dumps(info, indent=2))
    return 0 if (node_ok and canvas_ok and ffmpeg_path and RENDER_SCRIPT.is_file()) else 1


def _cmd_render(args: argparse.Namespace, config: Config) -> int:
    if args.bg:
        config.bg_color = args.bg
    if args.fg:
        config.fg_color = args.fg
    if args.width:
        config.canvas_width = args.width
    if args.height:
        config.canvas_height = args.height

    if args.input == "-":
        source = sys.stdin.read()
        default_out = Path("out/render.mp4")
    else:
        in_path = Path(args.input)
        source = in_path.read_text(encoding="utf-8")
        default_out = Path("out") / f"{in_path.stem}.mp4"

    output_path = Path(args.output) if args.output else default_out
    runner = LogoRunner(config)
    res = runner.render(source, output_path)
    if not res.ok:
        print(f"Render failed: {res.error}", file=sys.stderr)
        return 1

    print(
        json.dumps(
            {
                "ok": True,
                "video": str(res.video_path),
                "duration_seconds": res.duration_seconds,
                "frames": res.frames,
                "turtle_ops": res.turtle_ops,
                "blank": res.blank,
                "text_output": res.text_output,
            },
            indent=2,
        )
    )
    return 0


def _cmd_simulate(args: argparse.Namespace, config: Config) -> int:
    body = _read_text_arg(args.text, args.file)
    output_path = Path(args.output)
    storage = Storage(args.db or config.db_path)
    bot = Bot(config, storage=storage)
    notification = {
        "id": args.notification_id,
        "type": "mention",
        "account": {"acct": args.acct, "bot": False},
        "status": {
            "id": args.status_id,
            "visibility": args.visibility,
            "spoiler_text": args.cw or "",
            "content": body,
            "tags": [{"name": "logo"}] if args.force_logo_tag else [],
        },
    }
    res = bot.handle_notification(
        notification,
        dry_run=True,
        output_path=output_path,
        is_html=args.html,
    )
    print(json.dumps(res, indent=2))
    return 0 if res.get("action") in {"replied", "ignored", "empty_source"} else 1


def _cmd_demo(args: argparse.Namespace, config: Config) -> int:
    if args.vision_model:
        config.vision_model = args.vision_model
    storage = Storage(args.db or config.db_path)
    bot = Bot(config, storage=storage)
    riff_arg: bool | None = True if args.riff else (False if args.original else None)
    output_path = Path(args.output) if args.output else Path("out/demo.mp4")
    res = bot.generate_and_post_demo(
        riff=riff_arg,
        post=args.post,
        output_path=output_path,
        candidates=args.candidates,
        genome_candidates=args.genome_candidates,
        keep_candidates_dir=Path(args.keep_candidates) if args.keep_candidates else None,
        judge_prompt_path=Path(args.judge_prompt) if args.judge_prompt else None,
    )
    print(json.dumps(res, indent=2))
    return 0


def _cmd_judge(args: argparse.Namespace, config: Config) -> int:
    from .llm_demo import LlmDemoGenerator, load_judge_prompt

    if args.vision_model:
        config.vision_model = args.vision_model
    gen = LlmDemoGenerator(config, LogoRunner(config))
    prompt = load_judge_prompt(config, override_path=Path(args.prompt) if args.prompt else None)
    items = [(Path(p), Path(p).name) for p in args.images]
    verdict = gen.judge_images(items, judge_prompt=prompt)
    out = {
        "winner": verdict["winner"],
        "winner_file": str(items[verdict["winner"] - 1][0]) if verdict["winner"] else None,
        "title": verdict["title"],
        "commentary": verdict["commentary"],
        "scores": [
            {"candidate": idx, "file": str(items[idx - 1][0]), "score": sc, "reason": rsn}
            for idx, (sc, rsn) in sorted(verdict["scores"].items())
        ],
    }
    print(json.dumps(out, indent=2))
    return 0


def _cmd_poll(args: argparse.Namespace, config: Config) -> int:
    bot = Bot(config)
    results = bot.poll_notifications(dry_run=args.dry_run)
    print(json.dumps(results, indent=2))
    return 0


def _cmd_stats(args: argparse.Namespace, config: Config) -> int:
    storage = Storage(args.db or config.db_path)
    sync_result = None
    if args.sync:
        bot = Bot(config, storage=storage)
        sync_result = bot.sync_engagement(limit=args.limit)

    posts = storage.list_bot_posts(limit=args.limit)
    seeds = storage.list_seed_pool(limit=args.limit)
    out = {
        "sync": sync_result,
        "bot_posts": [
            {
                "id": p.id,
                "kind": p.kind,
                "status_id": p.status_id,
                "title": p.title,
                "judge_score": p.judge_score,
                "favourites_count": p.favourites_count,
                "reblogs_count": p.reblogs_count,
                "replies_count": p.replies_count,
                "engagement_score": p.engagement_score,
                "seed_family": p.seed_family,
                "parent_ids": p.parent_ids,
                "last_synced_at": p.last_synced_at,
                "created_at": p.created_at,
            }
            for p in posts
        ],
        "seed_pool": [
            {
                "id": s.id,
                "species": s.species,
                "seed_label": s.seed_label,
                "judge_score": s.judge_score,
                "judge_reason": s.judge_reason,
                "times_used": s.times_used,
            }
            for s in seeds
        ],
    }
    print(json.dumps(out, indent=2))
    return 0


def _cmd_auth(args: argparse.Namespace, config: Config) -> int:
    import httpx

    base_url = (args.url or config.api_base_url).rstrip("/")
    if not base_url:
        raise SystemExit("Pass --url or set LOGOTRON_API_BASE_URL")

    redirect_uri = "urn:ietf:wg:oauth:2.0:oob"
    scopes = "read write push"
    with httpx.Client(timeout=30) as client:
        app_resp = client.post(
            f"{base_url}/api/v1/apps",
            data={
                "client_name": "logotron",
                "redirect_uris": redirect_uri,
                "scopes": scopes,
            },
        )
        app_resp.raise_for_status()
        app = app_resp.json()

        from urllib.parse import urlencode

        auth_url = f"{base_url}/oauth/authorize?" + urlencode(
            {
                "client_id": app["client_id"],
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": scopes,
            }
        )
        print(f"Open this URL in your browser and authorize the account:\n\n  {auth_url}\n")
        code = input("Paste the authorization code: ").strip()
        if not code:
            raise SystemExit("No authorization code provided")

        tok_resp = client.post(
            f"{base_url}/oauth/token",
            data={
                "client_id": app["client_id"],
                "client_secret": app["client_secret"],
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code": code,
                "scope": scopes,
            },
        )
        tok_resp.raise_for_status()
        access_token = tok_resp.json()["access_token"]

        me_resp = client.get(
            f"{base_url}/api/v1/accounts/verify_credentials",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        me_resp.raise_for_status()
        me = me_resp.json()

    env_lines = [
        f"LOGOTRON_API_BASE_URL={base_url}",
        f"LOGOTRON_CLIENT_KEY={app['client_id']}",
        f"LOGOTRON_CLIENT_SECRET={app['client_secret']}",
        f"LOGOTRON_ACCESS_TOKEN={access_token}",
        f"LOGOTRON_BOT_ACCT={me.get('acct', '')}",
    ]
    if args.write_env:
        env_path = Path(args.write_env)
        existing = env_path.read_text(encoding="utf-8").splitlines() if env_path.is_file() else []
        updates = dict(line.split("=", 1) for line in env_lines)
        kept = [
            ln for ln in existing
            if "=" not in ln or ln.split("=", 1)[0].strip() not in updates
        ]
        env_path.write_text("\n".join(kept + env_lines) + "\n", encoding="utf-8")
        env_path.chmod(0o600)
        print(f"Authenticated as @{me.get('acct')} and updated {env_path}")
    else:
        print(f"Authenticated as @{me.get('acct')}:\n")
        print("\n".join(env_lines))
    return 0


def _cmd_run(config: Config) -> int:
    bot = Bot(config)
    bot.run_streaming()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="logotron",
        description="Mastodon Logo bot & headless jslogo video renderer",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="Verify Node, @napi-rs/canvas, ffmpeg, and config")

    p_auth = sub.add_parser("auth", help="Register an OAuth app and obtain an access token")
    p_auth.add_argument("--url", help="Instance base URL (e.g. https://gts.lmorchard.com)")
    p_auth.add_argument("--write-env", help="Write credentials into an .env file (mode 0600)")

    p_render = sub.add_parser("render", help="Render a .logo file directly to MP4 (no Mastodon)")
    p_render.add_argument("input", help="Path to .logo file, or '-' for stdin")
    p_render.add_argument("-o", "--output", help="Output MP4 path (default: out/<name>.mp4)")
    p_render.add_argument("--bg", help="Override canvas background color")
    p_render.add_argument("--fg", help="Override default pen color")
    p_render.add_argument("--width", type=int, help="Canvas width (default: 800)")
    p_render.add_argument("--height", type=int, help="Canvas height (default: 600)")

    p_sim = sub.add_parser(
        "simulate",
        help="Simulate the full bot pipeline on a post without talking to Mastodon",
    )
    p_sim.add_argument("--text", help="Post text (or HTML with --html)")
    p_sim.add_argument("--file", help="Read post text/HTML from file ('-' for stdin)")
    p_sim.add_argument("--cw", default="", help="Simulated Content Warning / title")
    p_sim.add_argument("--acct", default="tester@example.social", help="Simulated sender acct")
    p_sim.add_argument("--visibility", default="public", help="Simulated visibility")
    p_sim.add_argument("--html", action="store_true", help="Treat input as Mastodon HTML")
    p_sim.add_argument("--force-logo-tag", action="store_true", help="Include #logo tag metadata")
    p_sim.add_argument("--status-id", default="sim-1", help="Simulated status id")
    p_sim.add_argument("--notification-id", default="sim-notif-1", help="Simulated notification id")
    p_sim.add_argument("--db", help="Override SQLite path (e.g. ':memory:')")
    p_sim.add_argument("-o", "--output", default="out/simulated.mp4", help="Output MP4 path")

    p_demo = sub.add_parser("demo", help="Generate and test-render an LLM demo or riff")
    mode = p_demo.add_mutually_exclusive_group()
    mode.add_argument("--riff", action="store_true", help="Force riffing on a saved submission")
    mode.add_argument("--original", action="store_true", help="Force an original sketch")
    p_demo.add_argument("--post", action="store_true", help="Actually post the demo to Mastodon")
    p_demo.add_argument("--candidates", type=int, help="Number of PNG tournament candidates")
    p_demo.add_argument("--genome-candidates", type=int, help="Number of zero-LLM species genome candidates")
    p_demo.add_argument("--keep-candidates", help="Directory to save candidate .logo/.png + tournament.json")
    p_demo.add_argument("--vision-model", help="Override LOGOTRON_VISION_MODEL")
    p_demo.add_argument("--judge-prompt", help="Path to custom judge rubric prompt file")
    p_demo.add_argument("--db", help="Override SQLite path (e.g. ':memory:')")
    p_demo.add_argument("-o", "--output", help="Output MP4/PNG path (default: out/demo.mp4)")

    p_judge = sub.add_parser("judge", help="Run the VLM judge/captioner standalone on PNG files")
    p_judge.add_argument("images", nargs="+", help="Candidate PNG file path(s)")
    p_judge.add_argument("--prompt", help="Path to custom judge rubric prompt file")
    p_judge.add_argument("--vision-model", help="Override LOGOTRON_VISION_MODEL")

    p_poll = sub.add_parser("poll", help="Poll Mastodon notifications once")
    p_poll.add_argument("--dry-run", action="store_true", help="Do not post replies or dismiss")

    p_stats = sub.add_parser("stats", help="Inspect bot_posts engagement stats and seed_pool")
    p_stats.add_argument("--sync", action="store_true", help="Fetch latest Fediverse engagement counts first")
    p_stats.add_argument("--limit", type=int, default=25, help="Max posts/seeds to show")
    p_stats.add_argument("--db", help="Override SQLite path")

    sub.add_parser("run", help="Start the Mastodon streaming bot + scheduled demo loop")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config = Config.from_env()
    setup_logging(config)

    if args.command == "check":
        return _cmd_check(config)
    if args.command == "auth":
        return _cmd_auth(args, config)
    if args.command == "render":
        return _cmd_render(args, config)
    if args.command == "simulate":
        return _cmd_simulate(args, config)
    if args.command == "demo":
        return _cmd_demo(args, config)
    if args.command == "judge":
        return _cmd_judge(args, config)
    if args.command == "poll":
        return _cmd_poll(args, config)
    if args.command == "stats":
        return _cmd_stats(args, config)
    if args.command == "run":
        return _cmd_run(config)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
