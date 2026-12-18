from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser


@dataclass
class ParsedToot:
    has_trigger: bool
    title: str
    source: str
    raw_text: str


_FENCE_RE = re.compile(
    r"```([a-zA-Z0-9_-]*)[ \t]*\r?\n(.*?)```",
    re.DOTALL,
)
_INLINE_FENCE_RE = re.compile(r"```([a-zA-Z0-9_-]*)\s+(.*?)```", re.DOTALL)
_HASHTAG_LOGO_RE = re.compile(r"(?i)(?:^|(?<=\s))#logo(?=$|[\s.,!?;:])")
_TRAILING_TAGS_RE = re.compile(r"(?:\s+#[A-Za-z][A-Za-z0-9_]*)+$")
_MENTION_TEXT_RE = re.compile(r"(?:^|(?<=\s))@[A-Za-z0-9_.-]+(?:@[A-Za-z0-9_.-]+)?")
_COMMENT_TITLE_RE = re.compile(r"^\s*;+\s*(?:title\s*:\s*)?(.+?)\s*$", re.IGNORECASE)


def sanitize_title(raw_title: str, max_len: int = 120) -> str:
    """Clean a user-supplied title while keeping letters, digits, punctuation, and emoji."""
    if not raw_title:
        return ""
    cleaned_chars: list[str] = []
    for ch in raw_title:
        if ch in {"\n", "\r", "\t"}:
            cleaned_chars.append(" ")
            continue
        if ch in {"@", "#"}:
            continue
        cat = unicodedata.category(ch)
        # Drop control/format/surrogate chars except ZWJ and variation selectors used in emoji
        if cat.startswith("C") and ch not in {"\u200d", "\ufe0f", "\ufe0e"}:
            continue
        cleaned_chars.append(ch)
    collapsed = re.sub(r"\s+", " ", "".join(cleaned_chars)).strip()
    if len(collapsed) > max_len:
        collapsed = collapsed[:max_len].rstrip()
    return collapsed


def _normalize_logo_punctuation(text: str) -> str:
    # Mobile keyboards often turn Logo's `"` word prefix into smart quotes.
    return (
        text.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
    )


class _TootHTMLRenderer(HTMLParser):
    """Convert Mastodon HTML to plain text while tracking mentions and #logo hashtags."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.chunks: list[str] = []
        self.plain_chunks: list[str] = []
        self._skip_depth = 0
        self._in_hashtag_depth = 0
        self._hashtag_buf: list[str] = []
        self.found_logo_hashtag = False
        self.hashtag_positions: list[tuple[int, int, str]] = []
        self._in_code_block = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = dict(attrs)
        cls = (attrs_dict.get("class") or "").split()

        if self._skip_depth > 0:
            self._skip_depth += 1
            return

        if "h-card" in cls or ("mention" in cls and "hashtag" not in cls):
            self._skip_depth = 1
            return

        if "hashtag" in cls:
            self._in_hashtag_depth = 1
            self._hashtag_buf = []
        elif self._in_hashtag_depth > 0:
            self._in_hashtag_depth += 1

        if tag == "br":
            self.chunks.append("\n")
            self.plain_chunks.append("\n")
        elif tag == "pre":
            self._in_code_block = True
        elif tag in {"li"}:
            self.chunks.append("\n")
            self.plain_chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._skip_depth > 0:
            self._skip_depth -= 1
            return

        if self._in_hashtag_depth > 0:
            self._in_hashtag_depth -= 1
            if self._in_hashtag_depth == 0:
                tag_text = "".join(self._hashtag_buf).strip()
                if tag_text.lower() == "#logo":
                    self.found_logo_hashtag = True
                    # Insert marker so we know where #logo appeared
                    start = sum(len(c) for c in self.chunks)
                    self.chunks.append("\x00LOGO_TAG\x00")
                    self.hashtag_positions.append((start, start + 10, tag_text))
                else:
                    self.chunks.append(tag_text)
                self.plain_chunks.append(tag_text)
            return

        if tag == "pre":
            self._in_code_block = False
            self.chunks.append("\n")
            self.plain_chunks.append("\n")
        elif tag in {"p", "div"}:
            self.chunks.append("\n\n")
            self.plain_chunks.append("\n\n")

    def handle_data(self, data: str) -> None:
        self.plain_chunks.append(data)
        if self._skip_depth > 0:
            return
        if self._in_hashtag_depth > 0:
            self._hashtag_buf.append(data)
            return
        self.chunks.append(data)

    def handle_entityref(self, name: str) -> None:
        self.handle_data(html.unescape(f"&{name};"))

    def handle_charref(self, name: str) -> None:
        self.handle_data(html.unescape(f"&#{name};"))


def _extract_fenced_block(text: str) -> tuple[str | None, str]:
    match = _FENCE_RE.search(text) or _INLINE_FENCE_RE.search(text)
    if not match:
        return None, ""
    lang = (match.group(1) or "").strip().lower()
    code = match.group(2).strip()
    return lang, code


def _strip_trailing_hashtags(text: str) -> str:
    # Remove trailing hashtag lines or trailing #tags at end of post, without touching Logo's `#`
    lines = text.splitlines()
    while lines:
        stripped = lines[-1].strip()
        if not stripped:
            lines.pop()
            continue
        # Line consisting solely of #hashtags
        if re.fullmatch(r"(?:#[A-Za-z][A-Za-z0-9_]*\s*)+", stripped):
            lines.pop()
            continue
        break
    joined = "\n".join(lines)
    joined = _TRAILING_TAGS_RE.sub("", joined).strip()
    return joined


def _extract_title_from_source(source: str) -> str:
    for line in source.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        m = _COMMENT_TITLE_RE.match(stripped)
        if m:
            return sanitize_title(m.group(1))
        break
    return ""


def parse_toot(
    content: str,
    *,
    spoiler_text: str = "",
    tags: list[dict] | None = None,
    is_html: bool = True,
) -> ParsedToot:
    """
    Parse a Mastodon status (HTML or plain text) into trigger status, title, and Logo source.

    Trigger rules:
    - True if `#logo` (case-insensitive) appears in status tags, HTML hashtags, or text, OR
    - True if the post contains a fenced ```logo ... ``` code block.

    Source extraction order:
    1. Fenced code block (```logo ... ``` or ``` ... ```).
    2. If `#logo` is followed by non-empty code (excluding trailing hashtags), take text after `#logo`.
    3. Otherwise take the whole body with @mentions and #logo / trailing hashtags stripped.
    """
    if is_html:
        renderer = _TootHTMLRenderer()
        renderer.feed(content or "")
        renderer.close()
        body_no_mentions = "".join(renderer.chunks).strip()
        raw_text = "".join(renderer.plain_chunks).strip()
        found_logo_tag = renderer.found_logo_hashtag
    else:
        raw_text = (content or "").strip()
        body_no_mentions = _MENTION_TEXT_RE.sub("", raw_text).strip()
        found_logo_tag = False

    if tags:
        for t in tags:
            if str(t.get("name", "")).strip().lower() == "logo":
                found_logo_tag = True
                break

    if not found_logo_tag and _HASHTAG_LOGO_RE.search(raw_text):
        found_logo_tag = True

    fence_lang, fenced_code = _extract_fenced_block(body_no_mentions.replace("\x00LOGO_TAG\x00", "#logo"))
    if fence_lang == "logo":
        found_logo_tag = True

    if not found_logo_tag:
        return ParsedToot(
            has_trigger=False,
            title=sanitize_title(spoiler_text),
            source="",
            raw_text=raw_text,
        )

    source = ""
    if fenced_code:
        source = fenced_code
    else:
        marker = "\x00LOGO_TAG\x00"
        working = body_no_mentions
        if marker not in working:
            working = _HASHTAG_LOGO_RE.sub(marker, working, count=1)

        if marker in working:
            before, after = working.split(marker, 1)
            after_clean = _strip_trailing_hashtags(after.replace(marker, " ").strip())
            before_clean = _strip_trailing_hashtags(before.strip())
            if after_clean:
                source = after_clean
            else:
                source = before_clean
        else:
            source = _strip_trailing_hashtags(working)

        # Clean any remaining inline #logo occurrences and extra leading/trailing blank lines
        source = _HASHTAG_LOGO_RE.sub("", source).strip()

    source = _normalize_logo_punctuation(source).strip()

    title = sanitize_title(spoiler_text)
    if not title and source:
        title = _extract_title_from_source(source)

    return ParsedToot(
        has_trigger=True,
        title=title,
        source=source,
        raw_text=raw_text,
    )
