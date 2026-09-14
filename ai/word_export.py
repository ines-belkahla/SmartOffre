"""
Converts a text draft into a downloadable .docx (Word) file, for the 
"Download as Word" button in the interface.

Uses python-docx (a pure Python library) instead of a system tool -- 
no external binary to install, just `pip install python-docx`.

Includes robust markdown table rendering.
"""
import re
from io import BytesIO

from docx import Document
from docx.shared import Pt, RGBColor, Inches
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from .offer_structure import sanitize_offer_content, sanitize_offer_title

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
        # Skip separator lines more aggressively
        if _TABLE_SEPARATOR_PATTERN.match(line) or re.match(r"^\|[\s\-:]+\|$", line):
            continue
        match = _TABLE_ROW_PATTERN.match(line)
        if match:
            # Split by | and strip whitespace
            cells = [cell.strip() for cell in match.group(1).split("|")]
            # Filter out any cells that are just dashes or separators
            cells = [c for c in cells if not re.match(r"^[\s\-:]+$", c)]
            if cells:  # Only add if there's actual content
                table_data.append(cells)
    return table_data

def _add_inline_bold(paragraph, line: str, size: int) -> None:
    """Adds runs to a paragraph, switching to bold for **text** spans."""
    pos = 0
    for match in _BOLD_PATTERN.finditer(line):
        if match.start() > pos:
            run = paragraph.add_run(line[pos:match.start()])
            run.font.size = Pt(size)
        
        run = paragraph.add_run(match.group(1))
        run.bold = True
        run.font.size = Pt(size)
        pos = match.end()
        
    if pos < len(line):
        run = paragraph.add_run(line[pos:])
        run.font.size = Pt(size)


def _set_cell_background(cell, color_hex):
    """Set background color for a table cell."""
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:fill'), color_hex)
    tcPr.append(shd)


def _render_table(doc, table_lines: list) -> None:
    """Render a markdown table as an actual Word table."""
    table_data = _parse_markdown_table(table_lines)
    
    if not table_data:
        return
    
    # Find the maximum number of columns to handle uneven markdown tables safely
    num_cols = max(len(row) for row in table_data)
    num_rows = len(table_data)
    
    # Create table
    table = doc.add_table(rows=num_rows, cols=num_cols)
    table.style = 'Table Grid'
    
    # Set column widths evenly
    table_width = Inches(6.5)
    for column in table.columns:
        column.width = int(table_width / num_cols)
    
    # Populate table
    for row_idx, row_data in enumerate(table_data):
        row = table.rows[row_idx]
        is_header = (row_idx == 0)
        
        # Set row height for better spacing
        row.height = Pt(30)  # Increased from default for more spacing
        row.height_rule = 1  # WD_ROW_HEIGHT_RULE.ATLEAST
        
        for col_idx in range(num_cols):
            # Safely get cell content (defaults to empty string if row is short)
            cell_content = row_data[col_idx] if col_idx < len(row_data) else ""
            cell = row.cells[col_idx]
            
            cell.text = ""
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_before = Pt(3)
            paragraph.paragraph_format.space_after = Pt(3)
            _add_inline_bold(paragraph, cell_content, size=9)
            for run in paragraph.runs:
                run.font.name = "Times New Roman"
                run.bold = is_header or run.bold
            
            # Set header row background color
            if is_header:
                _set_cell_background(cell, 'E0E0E0')
            
            # Vertical alignment
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    
    # Add spacing after table
    doc.add_paragraph()

def texte_vers_word(
    titre: str,
    texte: str,
    offer_type: str = "commercial",
) -> bytes:
    """Render sanitized client-facing offer content as DOCX."""
    titre = _clean(sanitize_offer_title(titre))
    texte = _clean(sanitize_offer_content(texte))

    def _build(titre: str, texte: str) -> bytes:
        doc = Document()
        section = doc.sections[0]
        section.top_margin = Inches(.7)
        section.bottom_margin = Inches(.7)
        section.left_margin = Inches(.8)
        section.right_margin = Inches(.8)

        styles = doc.styles
        styles["Normal"].font.name = "Times New Roman"
        styles["Normal"].font.size = Pt(11)
        styles["Heading 2"].font.name = "Times New Roman"

        # --- Title ---
        title_para = doc.add_paragraph()
        title_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        document_label = (
            "OFFRE TECHNIQUE" if offer_type == "technical" else "OFFRE COMMERCIALE"
        )
        title_run = title_para.add_run(document_label + "\n")
        title_run.bold = True
        title_run.font.name = "Times New Roman"
        title_run.font.size = Pt(18)
        title_run.font.color.rgb = RGBColor(116, 33, 41)
        subtitle_run = title_para.add_run(titre)
        subtitle_run.bold = True
        subtitle_run.font.name = "Times New Roman"
        subtitle_run.font.size = Pt(13)

        # --- Body ---
        doc.add_paragraph()
        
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
                
                _render_table(doc, table_lines)
                continue
            
            # Handle headers
            header_match = _HEADER_PATTERN.match(line)
            if header_match:
                heading_depth = len(header_match.group(1))
                style_level = min(4, max(2, heading_depth - 1))
                p = doc.add_paragraph(style=f"Heading {style_level}")
                p.paragraph_format.space_before = Pt(12)
                p.paragraph_format.space_after = Pt(5)
                run = p.add_run(header_match.group(2))
                run.font.color.rgb = RGBColor(116, 33, 41)
                run.font.size = Pt(max(10, 14 - style_level))
            elif numbered_match := _NUMBERED_ITEM_PATTERN.match(line):
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Inches(.28)
                p.paragraph_format.first_line_indent = Inches(-.28)
                p.paragraph_format.space_after = Pt(4)
                marker = p.add_run(numbered_match.group(1) + ".\t")
                marker.bold = True
                marker.font.name = "Times New Roman"
                marker.font.size = Pt(10)
                _add_inline_bold(p, numbered_match.group(2), size=10)
            elif bullet_match := _BULLET_ITEM_PATTERN.match(line):
                p = doc.add_paragraph(style="List Bullet")
                p.paragraph_format.space_after = Pt(4)
                _add_inline_bold(p, bullet_match.group(1), size=10)
            elif line.strip() in {"[Nom]", "[Poste]"}:
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                p.paragraph_format.space_before = Pt(12)
                run = p.add_run(line.strip())
                run.bold = True
                run.font.size = Pt(10)
            elif line.strip():
                p = doc.add_paragraph()
                _add_inline_bold(p, line, size=11)
            else:
                doc.add_paragraph()
            
            i += 1

        buffer = BytesIO()
        doc.save(buffer)
        buffer.seek(0)
        return buffer.getvalue()

    try:
        return _build(titre, texte)
    except Exception:
        return _build(
            titre.encode("ascii", "ignore").decode(),
            texte.encode("ascii", "ignore").decode(),
        )
