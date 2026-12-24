"""Source of eval/questions_v2.jsonl: a second, fully held-out test set.

Answerable items were written from passages drawn at random (seed 20261223) among the sections
that the first set never used, before looking at what the system retrieves or answers.
`facts` are regular expressions that must all match; the script checks them against the
regulation and checks that the question does not give the answer away.
Drafted by an AI assistant, then reviewed line by line by the same assistant on 23 December 2026
(9 corrected, 1 removed). No aviation expert has reviewed them.
"""

import json
import re

from aerotrace.config import ROOT, Settings
from aerotrace.parsing import load_corpus
from aerotrace.verify import normalize

T, SH, TH, N = "transport airplane", "small helicopter", "transport category helicopter", "normal category airplane"  # fmt: skip
PCT = r" ?(percent|%)"

# (paragraph, question, expected answer in plain words, facts)
ANSWERABLE = [
    ("1.2", "What does IFSD stand for?", "In-flight shutdown", ["in flight shutdown"]),
    ("1.3(b)(1)", "In these rules, what sense does the word 'shall' carry?", "Imperative: it is an obligation", ["imperative"]),
    ("21.616(e)", "How must the maker of a TSO article identify sub-assemblies that leave its factory as FAA approved?", "Part number, plus name, trademark, symbol or other approved identification", ["part number", "name|trademark|symbol"]),
    ("21.325(a)", "Does an export certificate of airworthiness allow the aircraft to be flown?", "No, it does not authorize operation", ["not authorize|not allow|not permit"]),
    ("21.24(a)(1)(ii)", "How heavy may a primary category landplane be at most?", "2,700 pounds", ["2700"]),
    ("21.93(d)", "How is a voluntary design change classified if it may increase an airplane's MTOM?", "As a fuel efficiency change (as well as minor or major)", ["fuel efficiency change"]),
    ("21.191(e)", "Besides the races themselves, which flights does an experimental air racing certificate cover?", "Practice, and flying to and from the events", ["practic", "to (and|or) from|to/from"]),
    ("21.310(b)(2)", "After showing that a PMA article complies, can the applicant still modify it before the FAA inspects it?", "No change is allowed, unless the FAA authorizes it", ["may not|no change|cannot|not make"]),
    ("21.217", "How long does a provisional airworthiness certificate stay valid?", "As long as the corresponding provisional type certificate", ["provisional type certificate"]),
    ("21.20(b)", "Besides the evidence itself, what declaration must a type certificate applicant give the FAA?", "A statement certifying compliance with the requirements", ["statement"]),
    ("21.183(d)(1)", "To get a standard airworthiness certificate, a used aircraft must conform to an approved type design and to what else?", "Applicable Airworthiness Directives", ["airworthiness directive"]),
    ("21.221(d)", "How many hours must the manufacturer fly an aircraft before it gets a Class I provisional airworthiness certificate?", "At least 5 hours", ["5 hours"]),
    ("21.139(b)", "What does a production certificate holder need before moving one of its factories?", "FAA approval", ["approval|approved"]),
    ("23.2415(a)", f"What must the induction system of a {N} keep from building up?", "Ice and snow", [r"\bice\b", "snow"]),
    ("23.2240(c)(2)", f"Above which maximum operating altitude must a pressurized {N} have procedures that detect cabin damage before it causes rapid decompression?", "41,000 feet", ["41000"]),
    ("23.2115(b)", f"Up to what height is the initial climb distance measured for a single-engine {N}?", "50 feet (15 m) above the takeoff surface", ["50 feet"]),
    ("23.2330(b)", f"If there is a fire in the fire zone of an engine on a {N}, what must the engine still do?", "It must remain attached to the airplane", ["remain attached|stay attached|remains attached"]),
    ("23.2510(b)", f"How likely may a hazardous failure condition be in the systems of a {N}?", "Extremely remote", ["extremely remote"]),
    ("23.2165(b)", f"If a {N} is certified only for some icing conditions, what must it let the pilot do about the others?", "Detect them, and avoid or exit them", ["detect", "avoid|exit"]),
    ("23.2620", f"Which part of the flight manual needs FAA approval for a low-speed, level 1 {N}?", "The operating limitations", ["limitations"]),
    ("23.2310(a)", "How much spare buoyancy must a normal category seaplane have?", "80 percent more than needed to support its maximum weight in fresh water", ["80" + PCT]),
    ("25.1411(d)(2)", f"Where must liferafts be stowed on a {T}?", "Near exits through which they can be launched in an unplanned ditching", ["near (the )?exits|near an exit"]),
    ("25.855(c)", f"Which appendix contains the test for the liners of a Class C cargo compartment on a {T}?", "Appendix F (part III)", ["appendix f"]),
    ("25.812(f)(2)", f"What tells the pilots of a {T} that the emergency lights are not armed?", "A warning light", ["warning light"]),
    ("25.331(c)(1)", f"At which design speed must sudden full nose-up pitch control be investigated on a {T}?", "VA (maneuvering speed)", [r"\bv[ _]?a\b|maneuvering speed"]),
    ("25.787(b)", f"If a cabin stowage bin on a {T} is held by a latched door, which long-term effects must the design consider?", "Wear and deterioration in service", ["wear", "deteriorat"]),
    ("25.1309(a)(2)", f"What must non-required equipment on a {T} never do, even when it works abnormally?", "Adversely affect safety, or the proper functioning of required equipment", ["adversely affect"]),
    ("25.1435(a)(1)", f"How many times the design operating pressure must a hydraulic hose on a {T} withstand without rupture?", "4 times", [r"\b4(\.0)?\b"]),
    ("25.1351(b)(6)", f"Which quantities supplied by each generator should be shown to the crew of a {T}, for example?", "Voltage and current", ["voltage", "current"]),
    ("25.671(c)(3)(iii)", f"If a flight control jams on a {T}, what is the highest combined probability allowed for further failures that would prevent a safe landing?", "1/1000", [r"1/1000|1 in 1000|0\.001"]),
    ("25.963(d)", f"Near which parts of a {T} must a survivable crash not release dangerous amounts of fuel?", "The fuselage and the engines", ["fuselage", "engine"]),
    ("25.681(a)(2)", f"Which attachment parts must be included in the control system limit load tests of a {T}?", "Fittings, pulleys and brackets", ["fitting", "pulley", "bracket"]),
    ("25.783(d)(7)", f"When does a fuselage door on a {T} not need the full locking mechanism?", "When unlatching it would not result in a hazard", ["(not|no) .{0,20}hazard|no hazard|not hazardous"]),
    ("25.977(c)", f"How large must the clear area of a fuel tank outlet strainer be on a {T}?", "At least 5 times the area of the outlet line", ["5 times"]),
    ("25.149(c)", f"What is the upper limit of VMC on a {T}, relative to the reference stall speed?", "1.13 VSR", [r"1\.13"]),
    ("25.851(a)", f"How many hand fire extinguishers does the cabin of a {T} with 250 passengers need?", "4 (201 to 300 passengers)", [r"\b4\b"]),
    ("25.535(f)", f"Which drag coefficient is used for the immersed float condition of a {T}?", "0.133", [r"0?\.133"]),
    ("25.119", "What minimum climb gradient must an airliner reach in landing configuration with all engines operating?", "3.2 percent", [r"3\.2"]),
    ("25.1707(d)(1)", f"What must the independent electrical power sources of a {T} not share?", "A common ground terminating location", ["ground"]),
    ("25.979(b)(2)", f"During pressure fueling of a {T}, where must a failure of the automatic shutoff be shown?", "At each fueling station", ["fueling station"]),
    ("25.1587(b)(6)", f"For which three indicated values must the flight manual of a {T} give corrections?", "Airspeed, altitude and outside air temperature", ["airspeed", "altitude", "temperature"]),
    ("25.1167(c)", f"What must be evaluated for an accessory gearbox on a {T} that is not certificated as part of the engine?", "Possible misalignments and torsional loadings", ["misalignment", "torsional"]),
    ("25.841(b)(1)", f"How many valves must limit positive cabin pressure on a {T}?", "Two pressure relief valves", [r"\b2\b"]),
    ("25.735(c)(2)(ii)", f"How must the pilots of a {T} be able to overrule automatic brakes?", "By manual braking", ["manual"]),
    ("25.1163(a)(3)", f"Why must an engine-mounted accessory on a {T} be sealed?", "To prevent contamination of the engine oil system and the accessory system", ["contaminat"]),
    ("25.777(c)", f"For which range of pilot heights must the cockpit controls of a {T} move freely?", "5 ft 2 in to 6 ft 3 in", [r"5\D{0,8}2", r"6\D{0,8}3"]),
    ("25.811(e)(4)(i)", f"What colour is the arrow that marks a rotary exit handle on a {T}?", "Red", [r"\bred\b"]),
    ("25.699(b)", f"Which positions of the high-lift devices must be shown to the pilots of a {T}?", "Takeoff, en route, approach and landing", ["take ?off", "en ?route", "approach", "landing"]),
    ("26.33(e)", "By what date did type certificate holders have to submit their fuel tank CDCCL for approval?", "December 27, 2010", ["december 27, 2010|27 december 2010"]),
    ("26.35(a)(3)(ii)", "Besides adding a normally emptied tank, which changes bring an existing transport airplane under the fuel tank flammability rule for design changes?", "Changes to tank capacity, or changes that may increase flammability exposure", ["capacity|flammability exposure"]),
    ("27.903(d)(3)", f"What must a {SH} still be able to do in flight after all its engines shut down?", "Restart an engine", ["restart"]),
    ("27.777(b)", f"For which range of pilot heights must the cockpit controls of a {SH} move freely?", "5 ft 2 in to 6 ft 0 in", [r"5\D{0,8}2", r"6\D{0,8}0|6 f"]),
    ("27.1587(a)(1)", f"Which limiting envelope must the flight manual of a {SH} let the pilot determine?", "The height-velocity envelope", ["height velocity"]),
    ("27.1555(c)(1)", f"Where must usable fuel be marked on a {SH} without a fuel selector?", "At the fuel quantity indicator", ["fuel quantity indicator"]),
    ("27.659(a)(2)", f"Up to what speed must the mass balance of a {SH}'s rotor blades prevent flutter?", "Maximum forward speed", ["maximum forward speed"]),
    ("27.1337(d)(2)", f"In which case must a {SH} show its oil quantity in flight?", "If it has an oil transfer or reserve oil supply system", ["transfer|reserve"]),
    ("27.1509(a)", f"The autorotation rotor speed limit of a {SH} is a percentage of the lower of its design and tested maximum speeds. Which percentage?", "95 percent", ["95" + PCT]),
    ("27.1553", f"When unusable fuel is above the allowed threshold, how is it marked on the fuel gauge of a {SH}?", "With a red arc", ["red arc"]),
    ("27.33(d)", f"What must be true of the high pitch stop before a {SH} may offer extra rotor pitch for emergencies?", "It cannot be exceeded inadvertently", ["inadvertent"]),
    ("29.1415(b)(1)", f"How many life rafts must a {TH} have at minimum for ditching?", "Two", [r"\b2\b"]),
    ("29.177(a)(3)", f"What minimum sideforce must match the sideslip angle chosen by the applicant on a {TH}?", "0.1 g", [r"0?\.1 ?g"]),
    ("29.1183(a)", f"Below which capacity can the integral oil sump of a piston engine on a {TH} be non-fireproof?", "25 quarts", ["25 ?quart"]),
    ("29.811(c)(1)", f"When can one locating sign serve two floor exits in a {TH}?", "When both exits can be seen readily from that sign", ["seen|visible"]),
    ("29.861(b)", f"How long must parts essential to a controlled landing keep working in a powerplant fire on a Category B {TH}?", "At least 5 minutes", ["5 minutes"]),
    ("29.967(a)(2)", f"Which property must the padding of a fuel tank have on a {TH}?", "It must not absorb fuel", ["absor"]),
    ("29.1317(a)(2)", f"What must a flight-critical electronic function of a {TH} do after exposure to HIRF environment I?", "Automatically recover normal operation in a timely manner", ["recover"]),
    ("29.859(h)", f"What must surround heater fuel components placed in the ventilating air of a {TH}?", "Shrouds", ["shroud"]),
    ("33.87(b)(1)", "In the endurance test of a turbine aircraft engine, how long is each period of the takeoff and idle run?", "5 minutes", ["5 minute"]),
    ("33.29(e)", "If an engine's safety analysis depends on an instrument that aircraft do not always carry, how must the applicant declare it?", "Mandatory", ["mandatory"]),
    ("33.76(c)(7)(ii)", "In the small and medium flocking bird test of an airplane engine, how long must the power lever stay still after the ingestion?", "2 minutes", ["2 minutes"]),
    ("33.7(c)(12)", "Among the ratings and operating limitations of a turbine engine, what is counted to limit the life of each rotor disc and spacer?", "The number of start-stop stress cycles", ["stress cycles|start stop"]),
    ("33.73(b)", "Within how many seconds must an aircraft engine go from flight idle to 95 percent of takeoff thrust?", "5 seconds", ["5 seconds?"]),
    ("33.49(e)(1)(iii)", "How many additional hours must an airplane engine's turbosupercharger run on the bench?", "50 hours", ["50 (additional )?hours"]),
    ("33.96(a)", "How long is the ground locking test of an engine that can work as an APU?", "45 hours", ["45 hours"]),
    ("33.201(c)(4)", "In the early ETOPS engine test, how many vibration cycles are needed for each 60 rpm step?", "At least 300,000", ["300000"]),
    ("33.27(d)(1)(iv)", "After a rotor overspeed, which capability must an aircraft engine not lose?", "Being shut down", ["shut ?down"]),
    ("33.95(a)", "How many feathering cycles are required when an engine is tested with its propeller?", "25", [r"\b25\b"]),
    ("34.31(a)", "What is the highest smoke number allowed for in-use Class T8 turbine engines?", "30", [r"\b30\b"]),
    ("35.21(a)", "Which blade movement must no single failure cause in a reversible propeller?", "Unintended travel below the in-flight low-pitch position", ["low pitch"]),
    ("35.23(a)(3)", "In which case must a propeller control system indicate that its operating mode has changed?", "If flight crew action is required", ["action"]),
    ("35.4", "Can the continued airworthiness instructions of a propeller be unfinished at type certification?", "Yes, if a program ensures they are completed before the first aircraft delivery", ["incomplete|complet"]),
    ("36.103(e)", "Which noise stage must a new 50,000 kg airplane type meet if the application is made in 2022?", "Stage 5", ["stage 5"]),
    ("36.13(a)", "Which appendix gives the noise procedures for a modified tiltrotor?", "Appendix K", ["appendix k"]),
    ("39.5", "Which two findings make the FAA issue an airworthiness directive?", "An unsafe condition exists, and it is likely in other products of the same type design", ["unsafe condition", "type design"]),
    ("43.15(d)", "What must be done first when a progressive inspection system starts?", "Inspect the whole aircraft completely", ["complete|whole|entire"]),
    ("43.10(a)", "What does the 'life status' of a life-limited aircraft part record?", "Accumulated cycles, hours or other mandatory replacement limit", ["cycles", "hours"]),
    ("43.9(a)(4)", "Which three details must the person approving maintenance work put in the record?", "Signature, certificate number and kind of certificate", ["signature", "certificate number", "(kind|type) of certificate"]),
    ("45.15(d)", "What must a manufacturer do if a PMA part is too small to mark?", "Attach the information to the part or its container", ["attach|container"]),
    ("45.29(h)", "How high must registration marks be on an aircraft that enters an ADIZ?", "At least 12 inches", ["12 ?inch"]),
]  # fmt: skip

# B064 was removed in review. The other question numbers did not move.
OTHER = "Another US rule, not in our text"
GUIDE = "European rule, industry standard or guidance, not in our text"
APPX = "In an appendix that our text does not include"
PROD = "Specific product or company data"
OPEN = "The rules do not set this"
# (question, kind, why it has no answer in our text)
UNANSWERABLE = [
    ("How many flight attendants does an airline need for 180 passengers?", OTHER, "Part 121"),
    ("What is the maximum flight duty period for a two-pilot airline crew?", OTHER, "Part 117"),
    ("How far from clouds must a VFR flight stay in Class E airspace?", OTHER, "Part 91"),
    ("What share of airline mechanics must be drug tested at random each year?", OTHER, "Part 120"),
    ("How many months of experience does a mechanic need to get an airframe rating?", OTHER, "Part 65"),
    ("How long must a repair station keep its maintenance records?", OTHER, "Part 145"),
    ("At what age must US airline captains stop flying?", OTHER, "Part 121"),
    ("How soon must an airline report a service difficulty to the FAA?", OTHER, "Part 121. Part 21 covers manufacturers only"),
    ("How often must a drone pilot renew the aeronautical knowledge training?", OTHER, "Part 107"),
    ("When must the battery of an emergency locator transmitter be replaced?", OTHER, "Part 91"),
    ("How often must an altimeter be tested for IFR flight?", OTHER, "Part 91. Part 43 only says how to test"),
    ("How many landings in 90 days does a pilot need to carry passengers?", OTHER, "Part 61"),
    ("How often must a Part 135 pilot pass a line check?", OTHER, "Part 135"),
    ("What runway width must a certificated airport provide for an A380?", OTHER, "Part 139 and airport guidance"),
    ("What numerical probability does EASA AMC 25.1309 give for a catastrophic failure?", GUIDE, "EASA AMC 25.1309"),
    ("Which structural coverage does DO-178C require for Level B software?", GUIDE, "RTCA DO-178C"),
    ("How many design assurance levels does DO-254 define?", GUIDE, "RTCA DO-254"),
    ("Which DO-160 section covers lightning direct effects?", GUIDE, "RTCA DO-160"),
    ("Within how many hours must an EASA design organisation report an unsafe condition?", GUIDE, "EU Part 21"),
    ("What does AS9100 require for first article inspection?", GUIDE, "SAE AS9100 / AS9102"),
    ("Which ATA chapter covers landing gear?", GUIDE, "ATA iSpec 2200"),
    ("How many characters does an S1000D data module code have?", GUIDE, "S1000D"),
    ("How long does the MIL-STD-810 salt fog test last?", GUIDE, "MIL-STD-810"),
    ("Which steps does ARP4761 recommend for a common cause analysis?", GUIDE, "SAE ARP4761"),
    ("What CO2 limit does ICAO Annex 16 Volume III set for a new airplane type?", GUIDE, "ICAO Annex 16"),
    ("What is the largest lithium battery IATA allows in hand luggage?", GUIDE, "IATA rules"),
    ("Which advisory circular explains fatigue testing of composite structures?", GUIDE, "FAA AC 20-107"),
    ("What does the EU AI Act require for AI used in aircraft?", GUIDE, "EU AI Act"),
    ("Which sea state does EASA CS-27 require for helicopter ditching tests?", GUIDE, "EASA CS-27"),
    ("What flame temperature is used in the seat cushion oil burner test?", APPX, "Part 25, appendix F"),
    ("What liquid water content defines continuous maximum icing at 0 °C?", APPX, "Part 25, appendix C"),
    ("What share of the test passengers must be over 50 in an evacuation demonstration?", APPX, "Part 25, appendix J"),
    ("What field strength does HIRF environment I have at 10 GHz?", APPX, "Part 25, appendix L"),
    ("How many metres from brake release is flyover noise measured?", APPX, "Part 36, appendices A and B"),
    ("Which engine changes does the appendix on major alterations list?", APPX, "Part 43, appendix A"),
    ("What must be checked on the landing gear during a 100-hour inspection?", APPX, "Part 43, appendix D"),
    ("What hail concentration at 15,000 feet is used to certify a turbine engine?", APPX, "Part 33, appendix B"),
    ("What is the maximum takeoff weight of the Dassault Falcon 8X?", PROD, "Manufacturer data"),
    ("How much takeoff thrust does the LEAP-1A26 engine produce?", PROD, "Type certificate data sheet"),
    ("Which oil is approved for the Safran Arriel 2D engine?", PROD, "Manufacturer manual"),
    ("What is the nose wheel tyre pressure of an Airbus A320?", PROD, "Manufacturer manual"),
    ("How often must the main gearbox chip detector of an H160 be inspected?", PROD, "Maintenance manual"),
    ("What is the life limit of a CFM56-5B fan disc?", PROD, "Engine manual"),
    ("Which airworthiness directive returned the Boeing 737 MAX to service?", PROD, "A specific directive"),
    ("Which operating system runs the Thales flight management system?", PROD, "Company information"),
    ("What is the compressor pressure ratio of the Safran M88 engine?", PROD, "Manufacturer data"),
    ("How many aircraft did Dassault Aviation deliver last year?", PROD, "Company information"),
    ("What is the glide ratio of the Rafale?", PROD, "Manufacturer data"),
    ("Which supplier makes the landing gear of the Boeing 787?", PROD, "Company information"),
    ("Which alloy must be used for the wing skin of a transport airplane?", OPEN, "Rules ask for strength, not an alloy"),
    ("What minimum seat pitch must a transport airplane have?", OPEN, "Aisle width is set, seat pitch is not"),
    ("How many toilets does a transport airplane with 150 passengers need?", OPEN, "No such requirement"),
    ("How many millimetres thick must the windshield of a transport airplane be?", OPEN, "Only the impact result is set"),
    ("In which programming language must flight control software be written?", OPEN, "No such requirement"),
    ("After how many years must a transport airplane be retired from service?", OPEN, "Limits are in cycles or hours, set by the applicant"),
    ("How many cameras must a transport airplane have in the cabin?", OPEN, "No such requirement"),
    ("What colour must the passenger seats of a transport airplane be?", OPEN, "No such requirement"),
    ("What minimum battery capacity must an electric air taxi have?", OPEN, "No such number in these parts"),
    ("How many blades must the main rotor of a transport category helicopter have?", OPEN, "No such requirement"),
    ("What minimum internet speed must a transport airplane offer its crew?", OPEN, "No such requirement"),
]  # fmt: skip


def main() -> None:
    sections = load_corpus(Settings().corpus_dir)
    first = [json.loads(x) for x in (ROOT / "eval/questions.jsonl").read_text("utf-8").splitlines()]
    used = {i["section"] for i in first if i["section"]}
    items, problems = [], []
    for n, (cite, q, expected, facts) in enumerate(ANSWERABLE):
        sid = re.match(r"\d+\.\d+[a-z]?", cite)[0]
        path = tuple(re.findall(r"\(([^)]+)\)", cite))
        # The facts must be in the cited paragraph itself (or its children), not only the section
        # Rules sometimes number definitions without labels, so an empty path means "anywhere".
        text = " ".join(p.text for p in sections[sid].paragraphs if p.path[: len(path)] == path)
        for f in facts:
            if not re.search(f, normalize(text)):
                problems.append(f"{cite}: {f!r} is not in the cited paragraph: {text[:150]!r}")
            if not re.search(f, normalize(expected)):
                problems.append(f"{cite}: the expected answer does not match {f!r}")
            if re.search(f, normalize(q)):
                problems.append(f"{cite}: {f!r} is given in the question")
        if sid in used:
            problems.append(f"{cite}: section already used in the first set")
        items.append({"id": f"B{n + (n >= 64):03d}", "question": q, "gold": cite, "section": sid, "facts": facts,
                      "expected": expected, "kind": "answerable", "split": "test2"})  # fmt: skip
    for n, (q, kind, why) in enumerate(UNANSWERABLE):
        items.append({"id": f"V{n:03d}", "question": q, "gold": None, "section": None, "facts": [],
                      "expected": why, "kind": kind, "split": "test2"})  # fmt: skip
    questions = [i["question"].lower() for i in items + first]
    problems += [f"asked twice: {q}" for q in set(questions) if questions.count(q) > 1]
    if problems:
        raise SystemExit("\n".join(problems))
    out = ROOT / "eval" / "questions_v2.jsonl"
    out.write_text("\n".join(json.dumps(i) for i in items) + "\n", encoding="utf-8")
    print(len(ANSWERABLE), "answerable,", len(UNANSWERABLE), "unanswerable ->", out)


if __name__ == "__main__":
    main()
