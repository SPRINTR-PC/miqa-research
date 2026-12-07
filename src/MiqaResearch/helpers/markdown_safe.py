"""Render user-written Markdown with raw HTML escaped (spec #449): the HTML block and inline-HTML parsers are removed,
so `<script>` comes out as text, never as markup."""
import markdown
from django.utils.safestring import SafeString, mark_safe


class _NoRawHtml(markdown.Extension):
    def extendMarkdown(self, md):
        md.preprocessors.deregister("html_block")
        md.inlinePatterns.deregister("html")


def render_markdown_escaped(text: str) -> SafeString:
    return mark_safe(markdown.markdown(text or "", extensions=[_NoRawHtml()]))  # noqa: S308 - raw HTML is escaped
