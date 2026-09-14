"""
Converts a text draft into a downloadable PDF, for the "Download as PDF"
button in the interface.

Uses fpdf2 (a pure Python library) instead of a system tool like
wkhtmltopdf -- no external binary to install on the user's machine, just
`pip install fpdf2`.

Now includes proper markdown table rendering with auto-height rows.
"""
import re
from datetime import date

from fpdf import FPDF

from .offer_structure import sanitize_offer_content, sanitize_offer_title
from .paths import PROJECT_ROOT

LOGO_PATH = PROJECT_ROOT / "assets" / "mpsoft_logo.png"

_REPLACEMENTS = {
    "\u201c": '"', "\u201d": '"', "\u2018": "'", "\u2019": "'",
    "\u2014": "-", "\u2013": "-", "\u2026": "...", "\u2022": "-",
    "\u20ac": "EUR",
}

_HEADER_PATTERN = re.compile(r"^(#{1,6})\s+(.*)")
_BOLD_PATTERN = re.compile(r"\*\*(.+?)\*\*")
_TABLE_ROW_PATTERN = re.compile(r"^\|(.+)\|$")
_TABLE_SEPARATOR_PATTERN = re.compile(r"^\|[\s\-:]+\|$")
_NUMBERED_ITEM_PATTERN = re.compile(r"^\s*(\d+(?:\.\d+)*)[.)-]\s+(.+)$")
_BULLET_ITEM_PATTERN = re.compile(r"^\s*[-*]\s+(.+)$")


def _clean(text: str) -> str:
    for source, replacement in _REPLACEMENTS.items():
        text = text.replace(source, replacement)
    return text


def _parse_markdown_table(lines):
    """Parse markdown table lines into a 2D list of cells."""
    table_data = []
    for line in lines:
        line = line.strip()
        if _TABLE_SEPARATOR_PATTERN.match(line):
            continue
        match = _TABLE_ROW_PATTERN.match(line)
        if match:
            cells = [cell.strip() for cell in match.group(1).split("|")]
            cells = [c for c in cells if not re.match(r"^[\s\-:]+$", c)]
            if cells:
                table_data.append(cells)
    return table_data


def _write_inline_bold(pdf: FPDF, line: str, size: int, line_height: float) -> None:
    """Writes one line, switching to bold font for **text** spans."""
    pos = 0
    for match in _BOLD_PATTERN.finditer(line):
        if match.start() > pos:
            pdf.set_font("Helvetica", size=size)
            pdf.write(line_height, line[pos:match.start()])
        pdf.set_font("Helvetica", "B", size)
        pdf.write(line_height, match.group(1))
        pos = match.end()
    if pos < len(line):
        pdf.set_font("Helvetica", size=size)
        pdf.write(line_height, line[pos:])
    pdf.ln(line_height)
    pdf.set_x(pdf.l_margin)


def _render_table(pdf: FPDF, table_lines: list, col_widths: list = None) -> None:
    """Render a Markdown table with measured wrapping and repeated headers."""
    table_data = _parse_markdown_table(table_lines)
    if not table_data:
        return

    num_cols = max(len(row) for row in table_data)
    if col_widths is None:
        if num_cols == 3:
            col_widths = [pdf.epw * .47, pdf.epw * .20, pdf.epw * .33]
        else:
            col_widths = [pdf.epw / num_cols] * num_cols

    line_height = 4.4

    def cell_text(value: str) -> str:
        return _BOLD_PATTERN.sub(r"\1", value).strip()

    def measure_row(row: list[str], bold: bool) -> float:
        pdf.set_font("Helvetica", "B" if bold else "", 8.5)
        counts = []
        for col_idx in range(num_cols):
            text = cell_text(row[col_idx]) if col_idx < len(row) else ""
            lines = pdf.multi_cell(
                col_widths[col_idx] - 4,
                line_height,
                text,
                dry_run=True,
                output="LINES",
            )
            counts.append(max(1, len(lines)))
        return max(counts) * line_height + 4

    def draw_row(row: list[str], bold: bool) -> None:
        row_height = measure_row(row, bold)
        x_start = pdf.get_x()
        y_start = pdf.get_y()
        pdf.set_font("Helvetica", "B" if bold else "", 8.5)
        pdf.set_fill_color(204, 204, 204) if bold else pdf.set_fill_color(255, 255, 255)
        pdf.set_draw_color(40, 40, 40)
        for col_idx in range(num_cols):
            width = col_widths[col_idx]
            cell_content = cell_text(row[col_idx]) if col_idx < len(row) else ""
            pdf.rect(x_start, y_start, width, row_height, "DF")
            pdf.set_xy(x_start + 2, y_start + 2)
            pdf.multi_cell(width - 4, line_height, cell_content, align="L")
            x_start += width
        pdf.set_x(pdf.l_margin)
        pdf.set_y(y_start + row_height)

    header = table_data[0]
    header_height = measure_row(header, True)
    first_row_height = measure_row(table_data[1], False) if len(table_data) > 1 else 0
    if pdf.get_y() + header_height + first_row_height > pdf.h - pdf.b_margin:
        pdf.add_page()
    draw_row(header, True)
    for row in table_data[1:]:
        row_height = measure_row(row, False)
        if pdf.get_y() + row_height > pdf.h - pdf.b_margin:
            pdf.add_page()
            draw_row(header, True)
        draw_row(row, False)
    pdf.ln(5)

class OfferPDF(FPDF):
    def footer(self) -> None:
        self.set_y(-16)
        self.set_draw_color(160, 160, 160)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.set_y(-13)
        self.set_font("Helvetica", size=6.5)
        self.set_text_color(90, 90, 90)
        self.cell(
            0,
            4,
            "Manager Partner Software | 6, rue lac Toba, 1053 Les Berges du Lac, Tunis | (+216) 71 965 338",
            align="C",
            new_x="LMARGIN",
            new_y="NEXT",
        )
        self.set_font("Helvetica", size=7)
        self.cell(0, 4, f"Page {self.page_no()}", align="R")


def _draw_logo(pdf: FPDF) -> None:
    x, y = pdf.l_margin, 8
    if LOGO_PATH.exists():
        pdf.image(str(LOGO_PATH), x=x, y=y, h=24)
        return
    pdf.set_text_color(165, 165, 165)
    pdf.set_xy(x, y)
    pdf.set_font("Helvetica", "B", 24)
    pdf.cell(24, 9, "MP")
    pdf.set_text_color(205, 26, 42)
    pdf.set_xy(x + 5, y + 9)
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(25, 7, "Soft")
    pdf.set_text_color(90, 90, 90)
    pdf.set_xy(x, y + 18)
    pdf.set_font("Helvetica", "B", 4.5)
    pdf.cell(28, 3, "MANAGER PARTNER SOFTWARE", align="C")


def _recipient_title(client: str | None) -> str:
    value = " ".join(str(client or "").split())
    if not value:
        return "Le Directeur General"
    lowered = value.casefold()
    if lowered.startswith(("la ", "le ", "l'", "l’")):
        return f"Le Directeur General de {value}"
    if lowered.startswith("banque"):
        return f"Le Directeur General de la {value}"
    return f"Le Directeur General de {value}"


def _draw_letterhead(
    pdf: FPDF,
    reference: str,
    date_text: str,
    client: str | None,
) -> None:
    _draw_logo(pdf)
    pdf.set_text_color(135, 135, 135)
    pdf.set_xy(pdf.l_margin + 27, 18)
    pdf.set_font("Helvetica", size=13)
    pdf.cell(80, 7, "Manager Partner Software")

    pdf.set_text_color(0, 0, 0)
    pdf.set_xy(pdf.l_margin, 34)
    pdf.set_font("Helvetica", size=9)
    pdf.cell(pdf.epw / 2, 5, f"Ref : {reference}")
    pdf.cell(pdf.epw / 2, 5, f"Tunis, le {date_text}", align="R")

    pdf.set_xy(pdf.l_margin, 49)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(0, 5, "A l'attention de Monsieur", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, _recipient_title(client), align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_y(62)


def texte_vers_pdf(
    titre: str,
    texte: str,
    reference: str = ".............",
    date_text: str = "",
    client: str | None = None,
) -> bytes:
    """Render sanitized client-facing offer content as PDF."""
    titre = _clean(sanitize_offer_title(titre))
    texte = _clean(sanitize_offer_content(texte))
    reference = _clean(reference)
    date_text = _clean(date_text or date.today().strftime("%d/%m/%Y"))
    client = _clean(client) if client else None

    def _build(titre: str, texte: str) -> bytes:
        pdf = OfferPDF(format="A4")
        pdf.set_title(titre)
        pdf.set_author("Manager Partner Software")
        pdf.set_margins(11, 10, 11)
        pdf.set_auto_page_break(auto=True, margin=20)
        pdf.add_page()
        _draw_letterhead(pdf, reference, date_text, client)
        pdf.set_font("Helvetica", size=10)

        lines = texte.split("\n")
        i = 0
        
        while i < len(lines):
            line = lines[i]
            
            # Check if this is the start of a markdown table
            if _TABLE_ROW_PATTERN.match(line):
                table_lines = []
                while i < len(lines) and (_TABLE_ROW_PATTERN.match(lines[i]) or _TABLE_SEPARATOR_PATTERN.match(lines[i])):
                    table_lines.append(lines[i])
                    i += 1
                
                _render_table(pdf, table_lines)
                continue
            
            # Handle headers
            header_match = _HEADER_PATTERN.match(line)
            if header_match:
                heading_depth = len(header_match.group(1))
                next_content_index = i + 1
                while (
                    next_content_index < len(lines)
                    and not lines[next_content_index].strip()
                ):
                    next_content_index += 1
                followed_by_table = (
                    next_content_index < len(lines)
                    and bool(_TABLE_ROW_PATTERN.match(lines[next_content_index]))
                )
                required_space = 38 if followed_by_table else 18
                if pdf.get_y() + required_space > pdf.h - pdf.b_margin:
                    pdf.add_page()
                pdf.ln(3)
                pdf.set_text_color(0, 0, 0)
                pdf.set_font("Helvetica", "BU", max(9.0, 12.0 - heading_depth * .5))
                pdf.multi_cell(0, 6, header_match.group(2))
                pdf.set_text_color(0, 0, 0)
                pdf.ln(2)
            elif line.strip().casefold().startswith("objet :"):
                label, value = line.split(":", 1)
                pdf.set_font("Helvetica", "BU", 9.5)
                pdf.write(6, label)
                pdf.set_font("Helvetica", "B", 9.5)
                pdf.write(6, " :" + value)
                pdf.ln(10)
                pdf.set_x(pdf.l_margin)
            elif numbered_match := _NUMBERED_ITEM_PATTERN.match(line):
                marker = numbered_match.group(1) + "."
                body = numbered_match.group(2)
                marker_width = min(22.0, max(10.0, pdf.get_string_width(marker) + 4))
                body_width = pdf.epw - marker_width
                pdf.set_font("Helvetica", size=9.5)
                body_lines = pdf.multi_cell(body_width, 6, body, dry_run=True, output="LINES")
                if pdf.get_y() + max(1, len(body_lines)) * 6 > pdf.h - pdf.b_margin:
                    pdf.add_page()
                top = pdf.get_y()
                pdf.set_font("Helvetica", "B", 9.5)
                pdf.set_text_color(0, 0, 0)
                pdf.cell(marker_width - 3, 6, marker, align="R")
                pdf.set_text_color(0, 0, 0)
                pdf.set_xy(pdf.l_margin + marker_width, top)
                pdf.set_font("Helvetica", size=9.5)
                pdf.multi_cell(body_width, 6, body, new_x="LMARGIN", new_y="NEXT")
                pdf.ln(1)
            elif bullet_match := _BULLET_ITEM_PATTERN.match(line):
                pdf.set_fill_color(0, 0, 0)
                pdf.ellipse(pdf.l_margin + 2, pdf.get_y() + 2.3, 1.5, 1.5, style="F")
                pdf.set_x(pdf.l_margin + 7)
                pdf.set_font("Helvetica", size=9.5)
                pdf.multi_cell(pdf.epw - 7, 6, bullet_match.group(1), new_x="LMARGIN", new_y="NEXT")
                pdf.ln(1)
            elif line.strip() in {"[Nom]", "[Poste]"}:
                signature = [line.strip()]
                if i + 1 < len(lines) and lines[i + 1].strip() in {"[Nom]", "[Poste]"}:
                    signature.append(lines[i + 1].strip())
                    i += 1
                pdf.ln(7)
                pdf.set_font("Helvetica", "B", 9.5)
                for signature_line in signature:
                    pdf.cell(0, 6, signature_line, align="R", new_x="LMARGIN", new_y="NEXT")
            elif line.strip():
                if "**" in line:
                    _write_inline_bold(pdf, line, size=10, line_height=6.5)
                else:
                    pdf.set_font("Helvetica", size=10)
                    pdf.multi_cell(0, 6.5, line, align="J", new_x="LMARGIN", new_y="NEXT")
            else:
                pdf.ln(2.5)
            
            i += 1

        return bytes(pdf.output())

    try:
        return _build(titre, texte)
    except Exception:
        return _build(
            titre.encode("ascii", "ignore").decode(),
            texte.encode("ascii", "ignore").decode(),
        )
