from logotron.parser import parse_toot, sanitize_title


def test_sanitize_title():
    assert sanitize_title("hello world") == "hello world"
    assert sanitize_title("hey @paul@example.com check this out!") == "hey paulexample.com check this out!"
    assert sanitize_title("💖 emoji 🐢 should 🙃 work") == "💖 emoji 🐢 should 🙃 work"
    assert sanitize_title("  lots\nof\twhitespace  ") == "lots of whitespace"


def test_extract_program_source_classic_inline_logo_tag():
    content_html = (
        '<p><span class="h-card"><a href="https://toot.lmorchard.com/@logotron" '
        'class="u-url mention">@<span>logotron</span></a></span> boop boop '
        '<a href="https://toot.lmorchard.com/tags/logo" class="mention hashtag" rel="tag">'
        "#<span>logo</span></a> to randomwalk<br />"
        "repeat 1000 [<br />"
        "setpencolor (random 1 15)<br />"
        'make &quot;r random 3<br />'
        "if :r = 0 [ fd 20 ]<br />"
        "if :r = 1 [ rt 90 fd 20 ]<br />"
        "if :r = 2 [ lt 90 fd 20 ]<br />"
        "wait 1<br />]<br />end<br />fullscreen<br />randomwalk<br />wait 120<br />bye</p>"
    )
    expected = """to randomwalk
repeat 1000 [
setpencolor (random 1 15)
make "r random 3
if :r = 0 [ fd 20 ]
if :r = 1 [ rt 90 fd 20 ]
if :r = 2 [ lt 90 fd 20 ]
wait 1
]
end
fullscreen
randomwalk
wait 120
bye"""
    parsed = parse_toot(content_html)
    assert parsed.has_trigger
    assert parsed.source == expected


def test_extract_program_source_paragraphs():
    content_html = (
        '<p><span class="h-card"><a href="https://toot.lmorchard.com/@logotron" '
        'class="u-url mention">@<span>logotron</span></a></span></p>'
        "<p>random comment</p>"
        '<p><a href="https://gts.decafbad.com/tags/logo" class="mention hashtag">#<span>logo</span></a></p>'
        "<p>to randomwalk<br>repeat 1000 [<br>fd 20<br>]<br>end</p>"
        "<p>randomwalk</p>"
    )
    parsed = parse_toot(content_html)
    assert parsed.has_trigger
    assert parsed.source == "to randomwalk\nrepeat 1000 [\nfd 20\n]\nend\n\nrandomwalk"


def test_hashtag_at_end_case_insensitive():
    content_html = (
        '<p><span class="h-card"><a href="https://example.com/@logotron" class="u-url mention">'
        "@<span>logotron</span></a></span><br>"
        "repeat 4 [ fd 100 rt 90 ]<br>"
        '<a href="https://example.com/tags/Logo" class="mention hashtag">#<span>Logo</span></a> '
        '<a href="https://example.com/tags/turtle" class="mention hashtag">#<span>turtle</span></a></p>'
    )
    parsed = parse_toot(content_html)
    assert parsed.has_trigger
    assert parsed.source == "repeat 4 [ fd 100 rt 90 ]"


def test_fenced_logo_block_works_without_hashtag():
    body = "@logotron check out this spiral!\n```logo\n; Golden Spiral\nrepeat 36 [ fd repcount * 3 rt 91 ]\n```"
    parsed = parse_toot(body, is_html=False)
    assert parsed.has_trigger
    assert parsed.title == "Golden Spiral"
    assert parsed.source == "; Golden Spiral\nrepeat 36 [ fd repcount * 3 rt 91 ]"


def test_cw_overrides_comment_title_and_smart_quotes_normalized():
    body = "@logotron #logo\n; fallback title\nmake \u201cx 50\nfd :x"
    parsed = parse_toot(body, spoiler_text="Square ✨", is_html=False)
    assert parsed.has_trigger
    assert parsed.title == "Square ✨"
    assert parsed.source == '; fallback title\nmake "x 50\nfd :x'


def test_repcount_hash_is_preserved_inside_code():
    body = "@logotron repeat 10 [ fd # * 5 rt 90 ] #logo"
    parsed = parse_toot(body, is_html=False)
    assert parsed.has_trigger
    assert parsed.source == "repeat 10 [ fd # * 5 rt 90 ]"


def test_ignores_mention_without_logo_trigger():
    parsed = parse_toot("<p>@logotron hey how are you?</p>")
    assert not parsed.has_trigger
