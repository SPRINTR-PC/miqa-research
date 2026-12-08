"""Render user-written Markdown with raw HTML escaped (spec #449): the HTML block and inline-HTML parsers are removed,
so `<script>` comes out as text, never as markup. Links/images with a scheme other than http(s)/mailto lose their
href/src."""
from urllib.parse import urlparse

import markdown
from django.utils.safestring import SafeString, mark_safe
from markdown.treeprocessors import Treeprocessor

_SAFE_SCHEMES = {"", "http", "https", "mailto"}


class _UnsafeUrlStripper(Treeprocessor):
    def run(self, root):
        for element in root.iter():
            for attribute in ("href", "src"):
                url = element.get(attribute)
                if url is not None and urlparse(url.strip()).scheme.lower() not in _SAFE_SCHEMES:
                    element.attrib.pop(attribute)


class _NoRawHtml(markdown.Extension):
    def extendMarkdown(self, md):
        md.preprocessors.deregister("html_block")
        md.inlinePatterns.deregister("html")
        md.treeprocessors.register(_UnsafeUrlStripper(md), "strip_unsafe_urls", 5)


def render_markdown_escaped(text: str) -> SafeString:
    return mark_safe(markdown.markdown(text or "", extensions=[_NoRawHtml()]))  # noqa: S308 - raw HTML is escaped
