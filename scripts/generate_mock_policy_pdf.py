"""Generate the mock MP.PA.133 Knee Arthroplasty policy PDF into inputs/.

Run from repo root:
    python scripts/generate_mock_policy_pdf.py
"""
from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    PageBreak,
)


POLICY = {
    "id": "MP.PA.133",
    "title": "Knee Arthroplasty",
    "type": "MEDICAL_PA",
    "prior_authorization": "Required",
    "effective_date": "09/25",
    "revision_date": "06/25",
    "lines_of_business": [
        "COMMERCIAL_HMO",
        "COMMERCIAL_PPO",
        "MEDICARE_PA",
        "MEDICAID_HEALTH_CHOICES_PH",
        "CHIP",
        "MEDICARE_DSNP",
        "CHC_MLTSS",
        "FEHBP",
        "PSHBP",
    ],
    "procedure_codes": [
        ("27438", "Arthroplasty, patella; with prosthesis", "COVERED"),
        ("27446", "Arthroplasty, knee, condyle and plateau; medial OR lateral compartment Knee Arthroplasty", "COVERED"),
        ("27447", "Arthroplasty, knee, condyle and plateau; medial AND lateral compartments with or without patella resurfacing (total knee arthroplasty)", "COVERED"),
        ("27486", "Revision of total knee arthroplasty, with or without allograft; 1 component", "COVERED"),
        ("27487", "Revision of total knee arthroplasty, with or without allograft; femoral and entire tibial component", "COVERED"),
    ],
    "denials": [
        ("ACTIVE INFECTION CONTRAINDICATION",
         "A primary knee replacement is not medically reasonable and necessary when the following contraindications are present: Active infection of the knee joint or active systemic bacteremia.",
         ["27438", "27446", "27447"]),
        ("ACTIVE INFECTION CONTRAINDICATION",
         "A primary knee replacement is not medically reasonable and necessary when the following contraindications are present: Active skin infection or open wound within the planned surgical site of the knee.",
         ["27438", "27446", "27447"]),
        ("CONTRAINDICATION PRESENT",
         "A primary knee replacement is not medically reasonable and necessary when the following contraindications are present: Progressive neurological disease as the etiology for the pain, instability, or disability.",
         ["27438", "27446", "27447"]),
        ("CONTRAINDICATION PRESENT",
         "A primary knee replacement is not medically reasonable and necessary when the following contraindications are present: Allergy to the components of the specific implant.",
         ["27438", "27446", "27447"]),
        ("BMI INSUFFICIENT",
         "A primary knee replacement is not medically reasonable and necessary when the following contraindications are present: If the patient's BMI is > 50.",
         ["27438", "27446", "27447"]),
        ("CONTRAINDICATION PRESENT",
         "A primary knee replacement is not medically reasonable and necessary when the following contraindications are present: End-stage renal disease (dialysis).",
         ["27438", "27446", "27447"]),
        ("CONTRAINDICATION PRESENT",
         "A primary knee replacement is not medically reasonable and necessary when the following contraindications are present: Stage IV cancer or active cancer treatment without any one of the following exceptions: Hormonal remission therapy such as Lupron or Tamoxifen; Primary tumor involves the knee; Remission therapy for leukemia and lymphomas.",
         ["27438", "27446", "27447"]),
        ("FDA OFF LABEL",
         "Prosthetic devices without FDA approval are not covered.",
         ["27438", "27446", "27447", "27486", "27487"]),
        ("CONDITIONAL COVERAGE",
         "If patient is an active smoker, including recreational marijuana use, e-cigarettes, or vaping of any substance, unless the patient is counselled and referred to a smoking cessation program.",
         ["27438", "27446", "27447"]),
        ("LIMITATION DUE TO BODY HABITUS",
         "If BMI is > 40, provider is expected to work closely with patient to lower weight to as close to BMI of 40 as possible. Expectation rather than absolute contraindication; documents requirement for weight management efforts.",
         ["27438", "27446", "27447"]),
    ],
}


def build(pdf_path: Path) -> None:
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=LETTER,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
        title=f"{POLICY['id']} - {POLICY['title']}",
        author="Foundry IQ PA Showcase",
    )

    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Heading1"], textColor=colors.HexColor("#5B2A86"))
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], textColor=colors.HexColor("#5B2A86"))
    body = styles["BodyText"]
    small = ParagraphStyle("small", parent=styles["BodyText"], fontSize=8, textColor=colors.grey)

    story = []
    story.append(Paragraph(POLICY["id"], h1))
    story.append(Paragraph(POLICY["title"], h2))
    story.append(Spacer(1, 0.15 * inch))

    meta = [
        ["TYPE", POLICY["type"], "PRIOR AUTHORIZATION", POLICY["prior_authorization"]],
        ["EFFECTIVE DATE", POLICY["effective_date"], "REVISION DATE", POLICY["revision_date"]],
    ]
    meta_tbl = Table(meta, colWidths=[1.3 * inch, 2.0 * inch, 1.6 * inch, 1.6 * inch])
    meta_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F4EFF9")),
        ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#5B2A86")),
        ("TEXTCOLOR", (2, 0), (2, -1), colors.HexColor("#5B2A86")),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#D6C8E6")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D6C8E6")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(meta_tbl)
    story.append(Spacer(1, 0.2 * inch))

    story.append(Paragraph("Lines of Business", h2))
    lob_text = "  ".join(f"<font backColor='#D6C8E6'>&nbsp;{lob}&nbsp;</font>" for lob in POLICY["lines_of_business"])
    story.append(Paragraph(lob_text, body))
    story.append(Spacer(1, 0.25 * inch))

    story.append(Paragraph(f"Procedure Codes ({len(POLICY['procedure_codes'])})", h2))
    proc_data = [["Code", "Description", "Status"]]
    for code, desc, status in POLICY["procedure_codes"]:
        proc_data.append([code, Paragraph(desc, body), status])
    proc_tbl = Table(proc_data, colWidths=[0.8 * inch, 5.0 * inch, 0.9 * inch], repeatRows=1)
    proc_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#5B2A86")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8F5FB")]),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#D6C8E6")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D6C8E6")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(proc_tbl)
    story.append(PageBreak())

    story.append(Paragraph("Denial Classifications", h2))
    story.append(Spacer(1, 0.1 * inch))
    for cls, text, codes in POLICY["denials"]:
        story.append(Paragraph(
            f"<font color='#A8324B'><b>{cls}</b></font>", body))
        story.append(Paragraph(text, body))
        story.append(Paragraph(
            f"<b>Applies to codes:</b> {', '.join(codes)}", small))
        story.append(Spacer(1, 0.1 * inch))

    story.append(Spacer(1, 0.2 * inch))
    story.append(Paragraph(
        "This document is a mock policy generated for the Foundry IQ agentic retrieval "
        "showcase. It is not a real coverage determination. See docs/SPEC.md for context.",
        small))

    doc.build(story)


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    out_path = repo_root / "inputs" / "MP.PA.133-knee-arthroplasty.pdf"
    build(out_path)
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
