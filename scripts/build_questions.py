"""Source of eval/questions.jsonl.

Each answerable item was written from a randomly sampled passage (scripts/sample_passages.py)
before looking at what the retriever returns for it. `facts` are regular expressions; every
one must match the gold section, which this script checks. Questions were drafted by an AI
assistant and should be reviewed by a domain expert before any operational use.
"""

import json
import random
import re

from aerotrace.config import ROOT, Settings
from aerotrace.parsing import load_corpus
from aerotrace.verify import normalize

# (gold citation, question, [fact regexes])
ANSWERABLE = [
    ("25.1305(b)", "Which temperature indicators does a piston-powered transport airplane need for its engines?", ["carburetor air", "cylinder head"]),
    ("25.233(a)", "In what crosswind, in knots, must a large airliner stay free of uncontrollable ground loops?", ["20 knots|25 knots"]),
    ("25.675(a)", "What limits how far a flight control surface can travel on a transport category airplane?", ["stops"]),
    ("25.685(a)", "What hazards must control system details be protected against on transport airplanes, for example ice or loose items?", ["jamming", "chafing"]),
    ("25.952(b)", "On a transport airplane, what if a heat exchanger that uses fuel fails?", ["hazardous"]),
    ("25.1457(g)", "What colour must the cockpit voice recorder box be on a transport category airplane?", ["orange", "yellow"]),
    ("25.856(b)", "From how many passengers does the lower fuselage insulation of a transport airplane need burn-through resistance?", ["20"]),
    ("25.903(e)", "If all turbine engines windmill too slowly to produce ignition power, what does a transport airplane need for relight in flight?", ["power source independent|independent"]),
    ("25.785(g)", "What kind of restraint must pilots' seats have on a transport airplane?", ["shoulder harness", "single point"]),
    ("25.487(b)", "What load factor applies to the unsprung gear mass when a transport airplane bounces on landing?", ["20(\\.0)?"]),
    ("25.810(e)", "When a passenger door of an airliner has built-in stairs, under which conditions must evacuation still work?", ["inertia", "landing gear"]),
    ("25.775(d)", "After an obvious windshield failure on an airliner, what is the highest cabin altitude allowed for continued flight?", ["15000"]),
    ("25.631", "How heavy is the bird that the tail of a transport airplane must survive hitting?", ["8 pound"]),
    ("25.832(a)", "What ozone level may the cabin of an airliner never exceed above flight level 320?", ["0\\.25"]),
    ("25.509(b)", "If a transport airplane is towed from a wing point farther out than the wheels, which load components apply?", ["main gear"]),
    ("25.1517(b)", "How far below VMO must the turbulence penetration speed be on a transport airplane when Mach is not limiting?", ["35"]),
    ("25.1001(a)", "When can a transport airplane do without a fuel dumping system?", ["climb"]),
    ("25.869(c)", "Where are oxygen lines forbidden on a transport airplane?", ["fire zone"]),
    ("25.1182(b)", "For a wheel well located behind an engine firewall on a transport airplane, in which gear position is fire compliance shown?", ["retracted"]),
    ("25.125(c)", "What runway condition is used to establish the landing distance of a transport airplane?", ["dry", "level|smooth|hard"]),
    ("25.1715(b)", "What must the bonding path of the wiring system carry on an airliner with a grounded electrical network?", ["fault current"]),
    ("25.1197(b)", "How much CO2 can be discharged in a fuselage compartment of a transport airplane without a toxicity test?", ["5 pounds"]),
    ("25.525(d)", "What share of a seaplane's weight is lift assumed to carry during water impact, for transport airplanes?", ["2/3"]),
    ("25.1015(b)", "At what oil temperature are transport airplane oil tanks tested?", ["250"]),
    ("25.991(b)", "What happens on a transport airplane if a main fuel pump stops: what must take over?", ["emergency pump|another main pump"]),
    ("25.21(g)", "Below which takeoff weight do the extra icing paragraphs for performance apply on transport airplanes?", ["60000"]),
    ("29.965(d)", "How long is a large flat-walled fuel tank rocked during its test on a transport helicopter?", ["25 hours"]),
    ("29.771(b)", "In a transport helicopter with two pilot stations, what is required about control from each seat?", ["equal safety|either pilot position"]),
    ("29.427(b)", "How is asymmetric load split on the horizontal tail of a transport category rotorcraft when no better data exist?", ["100 percent", "50 percent"]),
    ("29.809(f)", "Above what height does a transport helicopter exit need a slide or rope?", ["6 feet"]),
    ("29.954", "Which lightning effects must not ignite fuel vapour in a transport helicopter?", ["direct", "swept"]),
    ("29.997", "Where is the fuel filter located in the fuel system of a transport category rotorcraft?", ["tank outlet"]),
    ("29.1045(a)", "Which transport rotorcraft must undergo cooling tests in climb?", ["category a"]),
    ("29.2", "Transport helicopters built after which date need a shoulder harness at every seat?", ["september 16"]),
    ("29.1387(d)", "What is the angle, each side, that defines the rear position light sector on a transport helicopter?", ["70"]),
    ("29.1143(f)", "For a transport helicopter with a 30-second one-engine-out rating, how is that power controlled?", ["automatic"]),
    ("29.1327(b)", "What compass error is tolerated in level flight on a transport helicopter?", ["10 degrees"]),
    ("33.83(c)", "Which operating changes must be assessed in the vibration test of an aircraft engine?", ["vane", "bleed"]),
    ("33.51", "Within how many seconds must a two-speed supercharged aircraft engine reach power after the gear change?", ["5 seconds"]),
    ("33.75(a)", "What must an aircraft engine manufacturer estimate for major and hazardous engine effects?", ["probability"]),
    ("33.93(a)", "What is done to an aircraft engine once its endurance test is finished?", ["disassembled"]),
    ("33.82", "What has to be recorded before an aircraft engine starts its endurance run?", ["adjustment setting"]),
    ("33.71(d)", "How must oil drains be secured on a turbine engine for engine certification?", ["locking"]),
    ("33.85(b)", "After the endurance run of an aircraft engine, which check is performed and at what altitude condition?", ["power check", "sea level"]),
    ("33.65", "What consequences of compressor surge are unacceptable for an aircraft engine?", ["flameout"]),
    ("33.67(b)", "How much free water per gallon is added to fuel in the icing demonstration of an aircraft engine?", ["0\\.025"]),
    ("33.39(a)", "With how much oil must a wet sump aircraft engine still lubricate properly?", ["half|1/2"]),
    ("33.5(c)", "Which safety assumptions must the engine manufacturer put in the installation manual?", ["reliability|maintenance checks|early warning"]),
    ("27.607(a)", "How many locking devices does a safety-critical bolt need on a small helicopter?", ["2 separate|2"]),
    ("27.961", "At which fuel temperature is vapour formation tested on a light helicopter?", ["110"]),
    ("27.602(a)", "When is a component considered a critical part on a normal category helicopter?", ["catastrophic"]),
    ("27.993(b)", "On a normal category rotorcraft, what do fuel lines need when they join parts that move relative to each other?", ["flexib"]),
    ("27.483", "In the one-wheel landing case of a normal category rotorcraft, what balances the leftover external loads?", ["inertia"]),
    ("27.67", "At what weight is the single-engine climb rate of a small twin-engine helicopter determined?", ["maximum weight"]),
    ("27.787(d)", "What precaution applies to lamps in the baggage hold of a small helicopter?", ["contact"]),
    ("27.1043(d)", "What factor corrects cylinder barrel temperature for hot days on a normal category rotorcraft?", ["0\\.7"]),
    ("27.1549(a)", "What marking shows the maximum safe limit on engine gauges of a normal category helicopter?", ["red"]),
    ("23.2005(a)", "What are the seat and weight limits for a normal category airplane?", ["19", "19000"]),
    ("23.2410", "What must the powerplant hazard assessment of a small airplane show about flight after a failure?", ["continued safe flight"]),
    ("23.2160(b)", "Above which altitude must a normal category airplane be free of cruise buffeting?", ["25000"]),
    ("23.2270(a)", "What must the cabin of a small airplane guarantee for occupants in a crash landing?", ["egress"]),
    ("23.2225(c)", "By what factor is maximum relief pressure multiplied for the pressurized cabin of a small airplane?", ["1\\.33"]),
    ("23.2100(c)", "How should a normal category airplane be configured when its empty weight is measured?", ["repeatable"]),
    ("23.2130(a)", "From what height is landing distance measured for a normal category airplane?", ["50 feet"]),
    ("23.2440(c)", "On a small airplane, how must components storing concentrated flammable fluids be protected from fire?", ["fire ?proof"]),
    ("21.6(a)", "Who is allowed to build a new aircraft under an existing type certificate?", ["holder|licensing"]),
    ("21.175(b)", "Which types of aircraft receive a special rather than a standard airworthiness certificate?", ["restricted|experimental|light sport"]),
    ("21.187(b)", "Who inspects an aircraft switched from restricted use back to carrying paying passengers?", ["mechanic|faa"]),
    ("21.140", "Does the FAA's inspection access stop at a production certificate holder's own facilities?", ["supplier"]),
    ("21.601(b)", "What exactly is a TSO?", ["minimum performance standard"]),
    ("21.119", "What rights does someone get from holding an STC?", ["airworthiness certificate|installation|production certificate"]),
    ("21.43", "Will the FAA certify a product type that is built in a factory abroad?", ["undue burden"]),
    ("21.190(d)", "Under light-sport rules, what must the manufacturer promise about safety problems found after delivery?", ["safety directive"]),
    ("26.41", "What does an implementation schedule contain for damage tolerance data on repairs?", ["timing|times"]),
    ("26.21(c)", "By what date did holders of STCs raising takeoff weight above 75,000 pounds have to comply with the limit of validity rule?", ["july 14"]),
    ("35.38", "Which propellers are exempt from showing lightning strike resistance?", ["wood"]),
    ("35.7(b)", "What must the applicant do if a propeller breaks during a certification test?", ["cause"]),
    ("35.22(b)", "What must a propeller whose pitch control relies on engine oil still allow if that oil system fails?", ["feather"]),
    ("43.17(e)", "Can a Canadian aircraft maintenance engineer sign off a major repair on a US aircraft?", ["may not|cannot|not approve|not allowed"]),
    ("43.11(a)", "What must the maintenance log entry include after an inspection?", ["date", "signature"]),
    ("45.21(c)", "How must registration marks look on a US aircraft?", ["contrast|legible|ornament"]),
    ("39.17", "What if a modification stops me from doing what an airworthiness directive asks?", ["alternative method of compliance"]),
    ("36.2(c)", "Who must agree if an applicant chooses to use a noise standard issued after the application date?", ["faa"]),
    ("34.5", "Who can approve a different emissions test procedure for an engine that cannot be tested the normal way?", ["administrator"]),
]  # fmt: skip

UNANSWERABLE = [
    "How many objectives does DO-178C define for Level A software?",
    "What is the maximum flight duty period for a two-pilot crew starting at 6 a.m.?",
    "What is the minimum age to obtain a private pilot certificate?",
    "What is the maximum altitude for flying a small drone without a waiver?",
    "Which DO-160 waveform is used for pin injection lightning tests?",
    "What tightening torque applies to the fan blade bolts of a CFM56-7B?",
    "Which ARP4754A objectives require independence for DAL A functions?",
    "How much does an Airbus A320neo cost?",
    "What flight visibility is required for VFR flight in Class C airspace?",
    "How many flight attendants must an airline carry on a flight with 180 passenger seats?",
    "How many hours after drinking alcohol may a pilot fly?",
    "How much reserve fuel is required for an IFR flight at night?",
    "What minimum rest must cabin crew receive between duty periods?",
    "Which penetrant dwell time is used for inspecting titanium forgings?",
    "How many simulator hours are needed for a Boeing 737 type rating?",
    "What is the length of the longest runway at Paris Orly?",
    "How many times may titanium powder be reused in laser powder bed fusion?",
    "What is the maximum detection range of the Rafale's RBE2 radar?",
    "What does DO-326A require in a security risk assessment?",
    "How often does an A350 need a C check?",
    "What insurance must a commercial space launch operator hold?",
    "What is the maximum weight of a carry-on bag on a US airline?",
    "Which S1000D issue introduced the business rules exchange file?",
    "What colour is the FAA inspector's badge?",
    "How do I configure a Jenkins pipeline for Robot Framework tests?",
    "What is the capital of Australia?",
    "How do I bake sourdough bread?",
    "What salary does a certification engineer earn in Toulouse?",
    "Which recurrent neural network is best for predictive maintenance?",
    "What is the medical certificate validity for airline pilots over 60?",
]


def main() -> None:
    sections = load_corpus(Settings().corpus_dir)
    items = []
    for n, (cite, q, facts) in enumerate(ANSWERABLE):
        sid = re.match(r"\d+\.\d+", cite)[0]
        text = normalize(sections[sid].text)
        for f in facts:
            assert re.search(f, text), f"{cite}: fact {f!r} is not in the gold section"
            leak = re.search(f, normalize(q))
            assert not leak, f"{cite}: fact {f!r} is already given in the question"
        items.append(
            {"id": f"A{n:03d}", "question": q, "gold": cite, "section": sid, "facts": facts}
        )
    for n, q in enumerate(UNANSWERABLE):
        items.append({"id": f"U{n:03d}", "question": q, "gold": None, "section": None, "facts": []})
    rng = random.Random(7)
    for kind, n_dev in (("A", 28), ("U", 10)):
        ids = [i["id"] for i in items if i["id"][0] == kind]
        dev = set(rng.sample(ids, n_dev))
        for i in items:
            if i["id"][0] == kind:
                i["split"] = "dev" if i["id"] in dev else "test"
    out = ROOT / "eval" / "questions.jsonl"
    out.write_text("\n".join(json.dumps(i) for i in items) + "\n", encoding="utf-8")
    print(len(items), "questions written to", out)


if __name__ == "__main__":
    main()
