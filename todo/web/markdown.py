"""Render task notes as Markdown.

Raw HTML is disabled (escaped as text), markdown-it's validateLink drops
javascript:/vbscript:/data: links, bare URLs are linkified, and every
link opens in a new tab.
"""

from __future__ import annotations

from markdown_it import MarkdownIt
from markupsafe import Markup
from mdit_py_plugins.tasklists import tasklists_plugin

_md = (
    MarkdownIt("commonmark", {"html": False, "linkify": True})
    .enable(["linkify", "table", "strikethrough"])
    .use(tasklists_plugin)
)


def _link_open(self, tokens, idx, options, env):
    tokens[idx].attrSet("target", "_blank")
    tokens[idx].attrSet("rel", "noopener noreferrer")
    return self.renderToken(tokens, idx, options, env)


_md.add_render_rule("link_open", _link_open)


def render_markdown(text: str | None) -> Markup:
    return Markup(_md.render(text or ""))
