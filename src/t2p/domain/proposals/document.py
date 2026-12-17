"""The proposal as a document, in Markdown or HTML.

Both formats are built from the same ``Proposal`` and use its ``total``, so the document always
matches the API. Open review items come first, because the proposal must not go out until a
person has decided them.

Every value that came from a firm, a client or the model (names, codes, evidence, notes) is
escaped, so text in a transcript cannot inject markup, links or scripts into the document.
"""

import html
import re
from dataclasses import dataclass
from typing import Final

from t2p.domain.money import format_cents
from t2p.domain.proposals.model import Proposal, ProposalReviewItem, ProposalStatus

_STATUS_LABELS: Final = {
    ProposalStatus.DRAFT: "Draft",
    ProposalStatus.NEEDS_REVIEW: "Needs review",
}
NO_CLIENT_NAME: Final = "Client name not found"


@dataclass(frozen=True)
class ProposalDocument:
    firm_name: str
    proposal: Proposal

    @property
    def client_label(self) -> str:
        return self.proposal.client_name or NO_CLIENT_NAME

    @property
    def date(self) -> str:
        return self.proposal.created_at.date().isoformat()

    @property
    def status_label(self) -> str:
        return _STATUS_LABELS[self.proposal.status]

    @property
    def resolved_review_items(self) -> tuple[ProposalReviewItem, ...]:
        return tuple(item for item in self.proposal.review_items if not item.is_open)


# ---------------------------------------------------------------------------------- Markdown

# Characters that could start formatting, a link, an image or code, end a table cell, or close a
# heading where user text appears. Line-start markers (- + > 1.) need no escape: user text never
# starts a line, because newlines in it are folded to spaces. < and & become entities, so no
# HTML tag or entity can be written.
_MARKDOWN_SPECIAL: Final = re.compile(r"([\\`*_\[\]|~#])")


def markdown_text(value: str) -> str:
    """``value`` as literal Markdown text on one line: no formatting, links or HTML."""
    one_line = " ".join(value.split())
    escaped = _MARKDOWN_SPECIAL.sub(r"\\\1", one_line)
    return escaped.replace("&", "&amp;").replace("<", "&lt;")


def render_markdown(document: ProposalDocument) -> str:
    proposal = document.proposal
    out: list[str] = [
        f"# Proposal for {markdown_text(document.client_label)}",
        "",
        f"**From:** {markdown_text(document.firm_name)}  ",
        f"**Date:** {document.date}  ",
        f"**Status:** {document.status_label}  ",
        f"**Priced from:** fee table version {proposal.fee_table_version}",
        "",
    ]

    open_items = proposal.open_review_items
    if open_items:
        out += [f"## Needs review before sending ({len(open_items)})", ""]
        for item in open_items:
            out.append(f"- **{markdown_text(item.reason)}**")
            if item.evidence:
                out.append(f"  Evidence: “{markdown_text(item.evidence)}”")
        out.append("")

    out += ["## Services", ""]
    if proposal.lines:
        out += [
            "| Service | Code | Quantity | Unit price | Pricing | Amount |",
            "|---|---|---:|---:|---|---:|",
        ]
        out += [
            f"| {markdown_text(line.name)} | {markdown_text(line.code)} | {line.quantity} "
            f"| {format_cents(line.unit_price)} | {markdown_text(line.pricing_note)} "
            f"| {format_cents(line.line_total)} |"
            for line in proposal.lines
        ]
        out.append(f"| **Total** | | | | | **{format_cents(proposal.total)}** |")
    else:
        out += ["No services on this proposal yet.", "", f"**Total:** {format_cents(0)}"]
    out.append("")

    resolved = document.resolved_review_items
    if resolved:
        out += ["## Review notes", ""]
        out += [
            f"- {markdown_text(item.reason)}: {markdown_text(item.resolution_note or '')}"
            for item in resolved
        ]
        out.append("")

    return "\n".join(out)


# ---------------------------------------------------------------------------------- HTML


def _e(value: str) -> str:
    return html.escape(value, quote=True)


_STYLE: Final = """
body{font:15px/1.5 system-ui,sans-serif;color:#1a1a1a;max-width:860px;margin:2rem auto;padding:0 1rem}
h1{font-size:1.6rem;margin:0 0 .5rem}h2{font-size:1.15rem;margin:1.75rem 0 .5rem}
dl{display:grid;grid-template-columns:max-content 1fr;gap:.15rem 1rem;margin:0}dt{color:#555}dd{margin:0}
table{width:100%;border-collapse:collapse}th,td{padding:.45rem .5rem;border-bottom:1px solid #e5e5e5;text-align:left}
th{font-weight:600;color:#555;font-size:.85rem}.num{text-align:right;font-variant-numeric:tabular-nums}
tfoot td{font-weight:700;border-bottom:0}code{font-size:.85em}
.review{border:1px solid #e0b252;background:#fff8e6;border-radius:6px;padding:.75rem 1rem}
.review ul{margin:.25rem 0 0;padding-left:1.1rem}.evidence{color:#555;font-style:italic}
""".strip()


def render_html(document: ProposalDocument) -> str:
    proposal = document.proposal
    parts: list[str] = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Proposal for {_e(document.client_label)}</title>",
        f"<style>{_STYLE}</style></head><body>",
        f"<h1>Proposal for {_e(document.client_label)}</h1>",
        "<dl>",
        f"<dt>From</dt><dd>{_e(document.firm_name)}</dd>",
        f"<dt>Date</dt><dd>{document.date}</dd>",
        f"<dt>Status</dt><dd>{document.status_label}</dd>",
        f"<dt>Priced from</dt><dd>fee table version {proposal.fee_table_version}</dd>",
        "</dl>",
    ]

    open_items = proposal.open_review_items
    if open_items:
        parts.append(
            f'<section class="review"><strong>Needs review before sending '
            f"({len(open_items)})</strong><ul>"
        )
        for item in open_items:
            evidence = (
                f'<br><span class="evidence">“{_e(item.evidence)}”</span>' if item.evidence else ""
            )
            parts.append(f"<li>{_e(item.reason)}{evidence}</li>")
        parts.append("</ul></section>")

    parts.append("<h2>Services</h2>")
    if proposal.lines:
        parts.append(
            "<table><thead><tr><th>Service</th><th>Code</th><th class=num>Quantity</th>"
            "<th class=num>Unit price</th><th>Pricing</th><th class=num>Amount</th>"
            "</tr></thead><tbody>"
        )
        parts += [
            f"<tr><td>{_e(line.name)}</td><td><code>{_e(line.code)}</code></td>"
            f"<td class=num>{line.quantity}</td><td class=num>{format_cents(line.unit_price)}</td>"
            f"<td>{_e(line.pricing_note)}</td><td class=num>{format_cents(line.line_total)}</td></tr>"
            for line in proposal.lines
        ]
        parts.append(
            f"</tbody><tfoot><tr><td colspan=5>Total</td>"
            f"<td class=num>{format_cents(proposal.total)}</td></tr></tfoot></table>"
        )
    else:
        parts.append(
            f"<p>No services on this proposal yet.</p><p><strong>Total:</strong> "
            f"{format_cents(0)}</p>"
        )

    resolved = document.resolved_review_items
    if resolved:
        parts.append("<h2>Review notes</h2><ul>")
        parts += [
            f"<li>{_e(item.reason)}: {_e(item.resolution_note or '')}</li>" for item in resolved
        ]
        parts.append("</ul>")

    parts.append("</body></html>")
    return "\n".join(parts)
