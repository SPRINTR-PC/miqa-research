from django import template

from helpers.markdown_safe import render_markdown_escaped

register = template.Library()
register.filter("markdown_escaped", render_markdown_escaped)
