"""Make text from a server safe to print."""

import re

# Control codes can clear a terminal, recolor it, or change its title. The last two
# ranges reverse the direction of text, which can disguise it. Tabs and new lines stay.
UNSAFE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def clean(text: str) -> str:
    """Remove codes that a terminal would act on. Saved files keep them."""
    return UNSAFE.sub("", text.replace("\r\n", "\n"))
