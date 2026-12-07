from django import template
from django.utils.safestring import mark_safe

from helpers.markdown_safe import render_markdown_safe

register = template.Library()


@register.filter
def markdown_safe(text):
    return mark_safe(render_markdown_safe(text))
