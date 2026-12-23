"""Creates the sample documents for Ana's claim. Run from the repository root:

uv run python data/samples/make_samples.py

Two kinds: digital PDFs (text you can select) and scans (a picture of a page, no text). The
photos next to them are real ones; see README.md in this folder for who took them.
"""

from pathlib import Path

from scans import as_pdf, draw_page, scanned
from simple_pdf import make_pdf

HERE = Path(__file__).parent

LINES = [
    ("L1", "Replace rear bumper", "661.16", "138.84"),
    ("L2", "Paint rear bumper", "495.87", "104.13"),
    ("L3", "Labour for bumper replacement", "165.29", "34.71"),
    ("L4", "Polish front left door", "198.35", "41.65"),
]
GARAGE = "Garage Auto Expert SRL - Repair estimate"
INVENTED = "Invented for a portfolio project."

ESTIMATE = [
    GARAGE,
    INVENTED,
    "Vehicle: B 123 ANA   Date: 2026-11-16",
    "",
    "Line Description Net VAT",
    *(" ".join(line) for line in LINES),
    "Total 1520.67 319.33 1840.00",
]

POLICE_REPORT = [
    "Police report no. 4471/2026 - Bucharest, Sector 3",
    INVENTED,
    "Date of report: 2026-11-15",
    "Reported by: Ana Marin",
    "Vehicle B 123 ANA was damaged while parked overnight on 2026-11-14.",
    "The other driver left the scene without giving their details.",
]


def estimate_scan() -> bytes:
    page = draw_page(
        GARAGE,
        [INVENTED, "Vehicle: B 123 ANA", "Date: 2026-11-16"],
        table=[("Line", "Description", "Net", "VAT"), *LINES],
        after=["Total  1520.67  319.33  1840.00"],
    )
    return as_pdf([scanned(page)])


def police_report_scan() -> bytes:
    return as_pdf([scanned(draw_page(POLICE_REPORT[0], POLICE_REPORT[1:]))])


if __name__ == "__main__":
    (HERE / "ana-repair-estimate.pdf").write_bytes(make_pdf([ESTIMATE]))
    (HERE / "ana-police-report.pdf").write_bytes(make_pdf([POLICE_REPORT]))
    (HERE / "ana-repair-estimate-scan.pdf").write_bytes(estimate_scan())
    (HERE / "ana-police-report-scan.pdf").write_bytes(police_report_scan())
    print("Wrote", ", ".join(p.name for p in sorted(HERE.glob("*.pdf"))))
