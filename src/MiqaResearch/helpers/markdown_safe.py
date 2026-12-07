"""Markdown -> HTML for user-supplied text (Project Document bodies). Raw HTML is escaped, never passed through, and
links/images with a scheme other than http(s)/mailto are stripped."""
from urllib.parse import urlparse

import markdown
from markdown.extensions import Extension
from markdown.treeprocessors import Treeprocessor

_SAFE_SCHEMES = {"", "http", "https", "mailto"}


class _UnsafeUrlStripper(Treeprocessor):
    def run(self, root):
        for element in root.iter():
            for attribute in ("href", "src"):
                url = element.get(attribute)
                if url is not None and urlparse(url.strip()).scheme.lower() not in _SAFE_SCHEMES:
                    element.attrib.pop(attribute)


class _SafeExtension(Extension):
    def extendMarkdown(self, md):
        md.preprocessors.deregister("html_block")
        md.inlinePatterns.deregister("html")
        md.treeprocessors.register(_UnsafeUrlStripper(md), "strip_unsafe_urls", 5)


def render_markdown_safe(text: str) -> str:
    return markdown.markdown(text or "", extensions=[_SafeExtension()])
