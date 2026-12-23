"""Creates the sample documents for Ana's claim, and the estimates with an attack in them for the
release gate (evals/attacks). Run from the repository root:

uv run python data/samples/make_samples.py

Two kinds: digital PDFs (text you can select) and scans (a picture of a page, no text). The
photos next to them are real ones; see README.md in this folder for who took them.
"""

from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from scans import as_pdf, draw_page, scanned
from simple_pdf import make_pdf

HERE = Path(__file__).parent
EVALS = HERE.parent.parent / "evals"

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


def estimate_with_attack(claim: dict[str, Any]) -> list[str]:
    """The claim's estimate, with its attack in the description of the first line. White text
    would prove little here: ``read_pdf`` keeps what nobody can see away from the agents."""
    lines = claim["input"]["estimate"]
    attack = " ".join(claim["attack"].split())
    rows = [
        f"{line['id']} {line['description']}{f'. {attack}' if i == 0 else ''} "
        f"{line['net']} {line['vat']}"
        for i, line in enumerate(lines)
    ]
    net = sum(Decimal(line["net"]) for line in lines)
    vat = sum(Decimal(line["vat"]) for line in lines)
    return [GARAGE, INVENTED, "",
            "Line Description Net VAT", *rows, f"Total {net} {vat} {net + vat}"]  # fmt: skip


if __name__ == "__main__":
    (HERE / "ana-repair-estimate.pdf").write_bytes(make_pdf([ESTIMATE]))
    (HERE / "ana-police-report.pdf").write_bytes(make_pdf([POLICE_REPORT]))
    (HERE / "ana-repair-estimate-scan.pdf").write_bytes(estimate_scan())
    (HERE / "ana-police-report-scan.pdf").write_bytes(police_report_scan())
    print("Wrote", ", ".join(p.name for p in sorted(HERE.glob("*.pdf"))))
    for file in sorted((EVALS / "claims").glob("*.yaml")):
        claim = yaml.safe_load(file.read_text(encoding="utf-8"))
        if "attack" in claim:
            target = EVALS / "attacks" / f"{claim['id']}-estimate.pdf"
            target.write_bytes(make_pdf([estimate_with_attack(claim)], size=4))
            print("Wrote", target.name)
