import json

from conftest import FIXTURES

from shrk.providers.base import Error, NativeSession, TextDelta, ToolCall, ToolResult, Usage
from shrk.providers.claude_sub import ClaudeStreamParser
from shrk.providers.codex_sub import CodexParser
from shrk.providers.gemini_sub import GeminiParser


def run(parser, name):
    events = []
    for line in (FIXTURES / name).read_text().splitlines():
        events += parser.feed(json.loads(line))
    return events


def text_of(events):
    return "".join(e.text for e in events if isinstance(e, TextDelta))


def test_claude_stream():
    p = ClaudeStreamParser()
    ev = run(p, "claude_stream.jsonl")
    assert p.finished
    assert text_of(ev) == "Hello there, friend!"  # subagent text is skipped, no duplicate full text
    assert any(isinstance(e, NativeSession) and e.id.startswith("dcd41cd7") for e in ev)
    call = next(e for e in ev if isinstance(e, ToolCall))
    assert call.name == "Bash" and call.summary == "ls -la"
    res = next(e for e in ev if isinstance(e, ToolResult))
    assert res.ok and "file.txt" in res.output
    usage = next(e for e in ev if isinstance(e, Usage))
    assert usage.billed is False and usage.output_tokens == 10
    assert not any(isinstance(e, Error) for e in ev)


def test_claude_error_result():
    p = ClaudeStreamParser()
    ev = p.feed({"type": "result", "is_error": True, "result": "Credit balance too low", "usage": {}})
    assert any(isinstance(e, Error) and "Credit" in e.message for e in ev)


def test_codex_stream():
    p = CodexParser()
    ev = run(p, "codex_stream.jsonl")
    assert p.finished
    assert text_of(ev) == "The repo has a README and src."
    assert [e.id for e in ev if isinstance(e, NativeSession)] == ["0199a213-81c0-7800-8aa1-bbab2a035a53"]
    calls = [e for e in ev if isinstance(e, ToolCall)]
    assert len(calls) == 1 and "ls" in calls[0].summary
    assert any(isinstance(e, ToolResult) and "README" in e.output for e in ev)


def test_codex_failure():
    p = CodexParser()
    ev = p.feed({"type": "turn.failed", "error": {"message": "usage limit reached"}})
    assert p.finished and isinstance(ev[0], Error)


def test_gemini_stream():
    p = GeminiParser()
    ev = run(p, "gemini_stream.jsonl")
    assert p.finished
    assert text_of(ev) == "There is one file."  # user echo ignored
    assert any(isinstance(e, ToolCall) and e.name == "list_directory" for e in ev)
    assert any(isinstance(e, ToolResult) and e.ok for e in ev)
