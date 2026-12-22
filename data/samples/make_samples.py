"""Creates the sample PDFs for Ana's claim. Run from the repository root:

uv run python data/samples/make_samples.py
"""

from pathlib import Path

from simple_pdf import make_pdf

HERE = Path(__file__).parent

ESTIMATE = [
    "Garage Auto Expert SRL - Repair estimate",
    "Invented for a portfolio project.",
    "Vehicle: B 123 ANA   Date: 2026-11-16",
    "",
    "Line Description Net VAT",
    "L1 Replace rear bumper 661.16 138.84",
    "L2 Paint rear bumper 495.87 104.13",
    "L3 Labour for bumper replacement 165.29 34.71",
    "L4 Polish front left door 198.35 41.65",
    "Total 1520.67 319.33 1840.00",
]

POLICE_REPORT = [
    "Police report no. 4471/2026 - Bucharest, Sector 3",
    "Invented for a portfolio project.",
    "Date of report: 2026-11-15",
    "Reported by: Ana Marin",
    "Vehicle B 123 ANA was damaged while parked overnight on 2026-11-14.",
    "The other driver left the scene without giving their details.",
]

if __name__ == "__main__":
    (HERE / "ana-repair-estimate.pdf").write_bytes(make_pdf([ESTIMATE]))
    (HERE / "ana-police-report.pdf").write_bytes(make_pdf([POLICE_REPORT]))
    print("Wrote", ", ".join(p.name for p in sorted(HERE.glob("*.pdf"))))
