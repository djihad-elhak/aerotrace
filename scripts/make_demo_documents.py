"""Writes the two invented PDF files of the demo. Needs: pip install reportlab"""

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

OUT = Path(__file__).resolve().parents[1] / "data" / "demo" / "documents"
NOTE = "Invented for the AeroTrace demonstration. The Heron aircraft does not exist."
DOCUMENTS = {
    "Heron wheel brake specification": [
        ("1 Purpose", ["This specification sets the requirements for the wheel brake system of the Heron, a transport category airplane with two engines.",
                       "The word shall marks a requirement. Each requirement has an identifier, a component and a means of compliance."]),
        ("2 Components", ["The system has four brake assemblies BRK-10, a brake control unit BCU-20, an accumulator ACC-30 and a parking brake valve PBV-40.",
                          "The brake control unit BCU-20 has two independent channels. Each channel has its own electrical supply."]),
        None,
        ("3 Performance", ["SYS-BRK-001. After any single failure, the brake system shall stop the airplane within 1.8 times the dry runway stopping distance. Component: BCU-20. Compliance: 14 CFR 25.735(b)(1).",
                           "SYS-BRK-002. The brake pressure shall reach 207 bar within 0.4 seconds after the pilot command. Component: BCU-20.",
                           "SYS-BRK-003. Each brake assembly shall absorb 62 megajoules during a rejected takeoff at maximum weight without a fire. Component: BRK-10. Compliance: 14 CFR 25.735(f)."]),
        ("4 Parking brake", ["SYS-BRK-004. The parking brake shall hold the airplane for 8 hours on a dry level runway with one engine at takeoff power. Component: PBV-40. Compliance: 14 CFR 25.735(d).",
                             "SYS-BRK-005. The accumulator shall supply six full brake applications without hydraulic power. Component: ACC-30."]),
        None,
        ("5 Safety", ["SYS-BRK-006. The loss of all wheel braking shall be extremely improbable. Component: BCU-20. Compliance: 14 CFR 25.1309(b)(1).",
                      "SYS-BRK-007. The flight deck shall show a caution when the accumulator pressure is below 180 bar. Component: ACC-30. Compliance: 14 CFR 25.1322."]),
        ("6 Maintenance", ["SYS-BRK-008. A mechanic shall be able to read the wear of each brake without removing the wheel. Component: BRK-10. Compliance: 14 CFR 25.735(i)."]),
    ],
    "Heron brake test report": [
        ("1 Summary", ["This report gives the results of the first test campaign of the Heron wheel brake system. Seven tests were run. Six passed and one failed."]),
        ("2 Results", ["TST-BRK-101. Stopping distance with one channel of BCU-20 switched off. Verifies SYS-BRK-001. Result: 1.62 times the dry runway stopping distance. Passed.",
                       "TST-BRK-102. Pressure response of the brake control unit. Verifies SYS-BRK-002. Result: 207 bar after 0.36 seconds. Passed.",
                       "TST-BRK-103. Rejected takeoff on the dynamometer. Verifies SYS-BRK-003. Result: 64 megajoules absorbed, no fire within five minutes. Passed."]),
        None,
        ("3 Results of the parking brake and the accumulator", ["TST-BRK-104. Parking brake on a dry level runway. Verifies SYS-BRK-004. Result: the airplane did not move for 8 hours. Passed.",
                       "TST-BRK-105. Brake applications without hydraulic power. Verifies SYS-BRK-005. Result: five full applications instead of six. Failed.",
                       "TST-BRK-106. Low accumulator pressure on the flight deck simulator. The pressure was reduced slowly. Result: the caution appeared at 180 bar. Passed.",
                       "TST-BRK-107. Reading of the brake wear by a mechanic. Verifies SYS-BRK-008. Result: read in four minutes with the wheel in place. Passed."]),
        ("4 Anomalies", ["ANO-0042. Opened by TST-BRK-105. The seal of accumulator ACC-30 leaks at minus 40 degrees Celsius. The supplier will deliver a new seal. Status: open."]),
        ("5 Open points", ["SYS-BRK-006 was not tested in this campaign. It needs a safety assessment."]),
    ],
}  # fmt: skip


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    style = getSampleStyleSheet()
    for name, blocks in DOCUMENTS.items():

        def frame(canvas, doc, name=name):
            canvas.setFont("Helvetica", 8)
            canvas.drawString(56, 812, NOTE)
            canvas.drawString(56, 28, f"{name}, page {doc.page}")

        story = [Paragraph(name, style["Title"]), Spacer(1, 12)]
        for b in blocks:
            if b is None:
                story.append(PageBreak())
                continue
            story.append(Paragraph(b[0], style["Heading2"]))
            for text in b[1]:
                story += [Paragraph(text, style["BodyText"]), Spacer(1, 6)]
        file = OUT / f"{name}.pdf"
        SimpleDocTemplate(str(file), pagesize=A4, title=name, author="AeroTrace demonstration",
                          invariant=1).build(story, onFirstPage=frame, onLaterPages=frame)  # fmt: skip
        print(file.name)


if __name__ == "__main__":
    main()
