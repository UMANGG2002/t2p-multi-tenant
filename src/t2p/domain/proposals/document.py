"""The proposal as a client-facing document, in Markdown or HTML.

This is what the client receives: who it is from and for, the services and their fees, the total
and a place to accept. Internal workings stay out of it: review items (open or resolved), status,
fee-table version and fee-table codes live in the API only. Open review items still block sending
(see ``signing.send``), so a document with undecided questions never reaches a client.

Both formats are built from the same ``Proposal`` and use its ``total``, so the document always
matches the API.

Every value that came from a firm, a client or the model (names, notes) is escaped, so text in a
transcript cannot inject markup, links or scripts into the document.
"""

import html
import re
from dataclasses import dataclass
from typing import Final

from t2p.domain.money import format_cents
from t2p.domain.proposals.model import Proposal

NO_CLIENT_NAME: Final = "Client name not found"
INTRO: Final = (
    "Thank you for the opportunity to work with you. This proposal sets out the services we "
    "discussed and the fee for each."
)
ACCEPTANCE: Final = "By signing below, you accept this proposal and the fees set out above."


@dataclass(frozen=True)
class ProposalDocument:
    firm_name: str
    proposal: Proposal

    @property
    def client_label(self) -> str:
        return self.proposal.client_name or NO_CLIENT_NAME

    @property
    def date(self) -> str:
        """Written out, for example ``December 17, 2026``."""
        day = self.proposal.created_at.date()
        return f"{day:%B} {day.day}, {day.year}"

    @property
    def reference(self) -> str:
        """A short, stable reference the client can quote, for example ``P-3F2A91C0``."""
        return f"P-{self.proposal.id.hex[:8].upper()}"

    @property
    def monogram(self) -> str:
        """The firm's first letter or digit, for the masthead mark."""
        return next((char.upper() for char in self.firm_name if char.isalnum()), "·")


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
        f"**Prepared by:** {markdown_text(document.firm_name)}  ",
        f"**Date:** {document.date}  ",
        f"**Reference:** {document.reference}",
        "",
        INTRO,
        "",
        "## Services",
        "",
    ]
    if proposal.lines:
        out += [
            "| Service | Quantity | Unit price | Pricing | Amount |",
            "|---|---:|---:|---|---:|",
        ]
        out += [
            f"| {markdown_text(line.name)} | {line.quantity} | {format_cents(line.unit_price)} "
            f"| {markdown_text(line.pricing_note)} | {format_cents(line.line_total)} |"
            for line in proposal.lines
        ]
        out.append(f"| **Total** | | | | **{format_cents(proposal.total)}** |")
    else:
        out += ["No services on this proposal yet.", "", f"**Total:** {format_cents(0)}"]

    out += [
        "",
        "## Acceptance",
        "",
        ACCEPTANCE,
        "",
        "Signature: ______________________________  ",
        "Name: ______________________________  ",
        "Date: ______________________________",
        "",
    ]
    return "\n".join(out)


# ---------------------------------------------------------------------------------- HTML


def _e(value: str) -> str:
    return html.escape(value, quote=True)


# Inline only: the route's Content-Security-Policy allows no fonts, images or outside styles.
_STYLE: Final = """
:root{--ink:#0f1b2d;--muted:#5d6b7e;--line:#e6e2d8;--paper:#fffdf8;--accent:#b8893b;--wash:#f6f1e6}
*{box-sizing:border-box}
html{background:#ece7dc}
body{margin:0;padding:3rem 1rem;color:var(--ink);font:15px/1.6 "Inter","Segoe UI",system-ui,-apple-system,sans-serif;-webkit-font-smoothing:antialiased}
.sheet{max-width:860px;margin:0 auto;background:var(--paper);border-radius:4px;overflow:hidden;box-shadow:0 1px 2px rgba(15,27,45,.06),0 24px 60px -20px rgba(15,27,45,.28)}
.masthead{display:flex;align-items:center;justify-content:space-between;gap:1rem;padding:1.6rem 3.5rem;background:var(--ink);color:#fff}
.brand{display:flex;align-items:center;gap:.85rem;min-width:0}
.mark{flex:none;display:grid;place-items:center;width:2.4rem;height:2.4rem;border:1.5px solid var(--accent);border-radius:50%;color:var(--accent);font:600 1.05rem/1 Georgia,"Times New Roman",serif}
.firm{font-weight:600;letter-spacing:.01em;overflow-wrap:anywhere}
.kind{flex:none;font-size:.72rem;letter-spacing:.32em;text-transform:uppercase;color:#c9d1dc}
.body{padding:3.25rem 3.5rem 2.75rem}
.eyebrow{margin:0 0 .4rem;font-size:.72rem;font-weight:600;letter-spacing:.24em;text-transform:uppercase;color:var(--accent)}
h1{margin:0;font:400 2.75rem/1.1 "Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;letter-spacing:-.01em;overflow-wrap:anywhere}
.lede{max-width:34rem;margin:1.1rem 0 0;color:var(--muted);font-size:1.02rem}
.meta{display:grid;grid-template-columns:repeat(3,1fr);gap:1.5rem;margin:2.5rem 0 0;padding:1.25rem 0;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
.meta div{min-width:0}
dt{font-size:.7rem;font-weight:600;letter-spacing:.18em;text-transform:uppercase;color:var(--muted)}
dd{margin:.2rem 0 0;font-weight:500;overflow-wrap:anywhere}
h2{margin:2.75rem 0 1rem;font:400 1.45rem/1.2 "Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif}
table{width:100%;border-collapse:collapse}
th{padding:0 .75rem .65rem;font-size:.7rem;font-weight:600;letter-spacing:.16em;text-transform:uppercase;color:var(--muted);text-align:left;border-bottom:1.5px solid var(--ink)}
td{padding:1rem .75rem;border-bottom:1px solid var(--line);vertical-align:top}
th:first-child,td:first-child{padding-left:0}th:last-child,td:last-child{padding-right:0}
.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.service{display:block;font-weight:500;overflow-wrap:anywhere}
.note{display:block;margin-top:.15rem;font-size:.82rem;color:var(--muted)}
tfoot td{padding:1.15rem .75rem;border:0;background:var(--ink);color:#fff;font-weight:600}
tfoot td:first-child{padding-left:1.25rem;font-size:.72rem;letter-spacing:.24em;text-transform:uppercase;color:#c9d1dc;vertical-align:middle}
tfoot td:last-child{padding-right:1.25rem;font-size:1.4rem;color:#fff}
.empty{padding:1.25rem;background:var(--wash);border-radius:4px;color:var(--muted)}
.empty strong{color:var(--ink)}
.accept{margin-top:3rem;padding:1.75rem 2rem;background:var(--wash);border-left:3px solid var(--accent);border-radius:2px}
.accept h2{margin:0 0 .4rem}
.accept p{margin:0;color:var(--muted)}
.sign{display:grid;grid-template-columns:2fr 1.4fr 1fr;gap:1.75rem;margin-top:2.75rem}
.sign div{padding-top:.45rem;border-top:1px solid var(--ink);font-size:.7rem;letter-spacing:.18em;text-transform:uppercase;color:var(--muted)}
.foot{display:flex;justify-content:space-between;gap:1rem;padding:1.1rem 3.5rem;border-top:1px solid var(--line);font-size:.78rem;color:var(--muted)}
.foot span{overflow-wrap:anywhere}
@media (max-width:640px){
body{padding:0}.sheet{border-radius:0}
.masthead,.body,.foot{padding-left:1.4rem;padding-right:1.4rem}
h1{font-size:2.1rem}.meta{grid-template-columns:1fr 1fr}.sign{grid-template-columns:1fr}
th.hide,td.hide{display:none}
}
@media print{
@page{margin:14mm}
html,body{background:#fff;padding:0}
.sheet{box-shadow:none;border-radius:0;max-width:none}
.masthead,tfoot td,.accept{-webkit-print-color-adjust:exact;print-color-adjust:exact}
tr,.accept{break-inside:avoid}
}
""".strip()


def render_html(document: ProposalDocument) -> str:
    proposal = document.proposal
    client = _e(document.client_label)
    firm = _e(document.firm_name)
    parts: list[str] = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Proposal for {client} · {firm}</title>",
        f"<style>{_STYLE}</style></head><body>",
        '<main class="sheet">',
        '<header class="masthead"><div class="brand">'
        f'<span class="mark">{_e(document.monogram)}</span><span class="firm">{firm}</span>'
        '</div><span class="kind">Proposal</span></header>',
        '<div class="body">',
        '<p class="eyebrow">Prepared for</p>',
        f"<h1>{client}</h1>",
        f'<p class="lede">{_e(INTRO)}</p>',
        '<dl class="meta">',
        f"<div><dt>Date</dt><dd>{document.date}</dd></div>",
        f"<div><dt>Reference</dt><dd>{document.reference}</dd></div>",
        f"<div><dt>Prepared by</dt><dd>{firm}</dd></div>",
        "</dl>",
        "<h2>Services</h2>",
    ]

    if proposal.lines:
        parts.append(
            "<table><thead><tr><th>Service</th><th class=num>Qty</th>"
            '<th class="num hide">Unit price</th><th class=num>Amount</th>'
            "</tr></thead><tbody>"
        )
        parts += [
            f'<tr><td><span class="service">{_e(line.name)}</span>'
            f'<span class="note">{_e(line.pricing_note)}</span></td>'
            f"<td class=num>{line.quantity}</td>"
            f'<td class="num hide">{format_cents(line.unit_price)}</td>'
            f"<td class=num>{format_cents(line.line_total)}</td></tr>"
            for line in proposal.lines
        ]
        parts.append(
            "</tbody><tfoot><tr><td colspan=3>Total</td>"
            f"<td class=num>{format_cents(proposal.total)}</td></tr></tfoot></table>"
        )
    else:
        parts.append(
            '<p class="empty">No services on this proposal yet. '
            f"<strong>Total: {format_cents(0)}</strong></p>"
        )

    parts += [
        '<section class="accept">',
        "<h2>Acceptance</h2>",
        f"<p>{_e(ACCEPTANCE)}</p>",
        '<div class="sign"><div>Signature</div><div>Name</div><div>Date</div></div>',
        "</section>",
        "</div>",
        f'<footer class="foot"><span>{firm}</span><span>{document.reference}</span></footer>',
        "</main></body></html>",
    ]
    return "\n".join(parts)
