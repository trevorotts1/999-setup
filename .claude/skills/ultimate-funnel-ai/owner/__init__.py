"""N02: approvals and "show my campaign" for claude-nine by itself.

The person's yes is asked with an exact question, given only at the person's own terminal,
tied to that one action, used once, with an end time, and can be taken back. "Show my
campaign" prints the stored campaign in plain words and writes one plain page file under the
install's own data folder. With Command Center present (paired mode) both step aside.
"""
from __future__ import annotations

from owner.approvals import OwnerApprovals, RealTerminal, question_lines, terminal_command
from owner.local import data_dir, paired, stepped_aside_line
from owner.shapes import NoClient, NotAuthorized, Refusal, SteppedAside
from owner.show import FileRecords, collect_campaign, render_html, render_text, show_campaign

__all__ = [
    "OwnerApprovals", "RealTerminal", "question_lines", "terminal_command",
    "data_dir", "paired", "stepped_aside_line",
    "Refusal", "NoClient", "NotAuthorized", "SteppedAside",
    "FileRecords", "collect_campaign", "render_text", "render_html", "show_campaign",
]
