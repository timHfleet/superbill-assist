"""Rule-based coding engine for Superbill Assist.

Reads a visit note and suggests ICD-10-CM diagnosis codes, CPT procedure codes,
an office E/M level (2021+ rules: medical decision-making or total time), and
documentation alerts. Fix-level alerts include a draft provider query and, for
the demo, a sample answer that can be applied to the note.

Suggestions only: a certified coder reviews every claim.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from typing import Callable, Optional

NEGATION = re.compile(r"\b(no|denies|denied|without|negative for)\b")
LEVEL_NAMES = ["", "straightforward", "low", "moderate", "high"]


@dataclass
class Hit:
    start: int
    length: int


@dataclass
class Evidence:
    before: str
    match: str
    after: str

    def text(self) -> str:
        return f"{self.before}{self.match}{self.after}"


@dataclass
class Code:
    type: str                 # "dx" (ICD-10-CM) or "cpt"
    code: str
    desc: str
    evidence: Optional[Evidence]
    kind: Optional[str] = None  # chronic, acute, status
    flag: Optional[str] = None  # query, check, incomplete


@dataclass
class Alert:
    id: str
    sev: str                  # "fix" blocks sending to the coder, "tip" is advice
    title: str
    detail: str
    query: Optional[str] = None
    answer: Optional[str] = None
    patch: Optional[Callable[[str], str]] = field(default=None, repr=False)


@dataclass
class MdmElement:
    label: str
    level: int
    why: str


@dataclass
class Analysis:
    codes: list[Code]
    alerts: list[Alert]
    em: str
    is_new: bool
    basis: str
    minor_procedure: bool
    mdm: list[MdmElement]

    @property
    def ready_for_coder(self) -> bool:
        return not any(a.sev == "fix" for a in self.alerts)

    def to_dict(self) -> dict:
        return {
            "codes": [asdict(c) for c in self.codes],
            "alerts": [{k: v for k, v in asdict(a).items() if k != "patch"} | {"can_apply": a.patch is not None}
                       for a in self.alerts],
            "em": self.em,
            "is_new": self.is_new,
            "basis": self.basis,
            "minor_procedure": self.minor_procedure,
            "mdm": [asdict(m) for m in self.mdm],
            "ready_for_coder": self.ready_for_coder,
        }


def _sub_once(pattern: str, repl: str) -> Callable[[str], str]:
    return lambda note: re.sub(pattern, repl, note, count=1, flags=re.I)


class _Note:
    """Helpers bound to one note's text."""

    def __init__(self, raw: str):
        self.raw = raw

    def has(self, pattern: str) -> bool:
        return re.search(pattern, self.raw, re.I) is not None

    def hit(self, pattern: str) -> Optional[Hit]:
        """First match that isn't negated in its own clause ("no cough", "denies chest pain")."""
        for m in re.finditer(pattern, self.raw, re.I):
            clause = re.split(r"[.;\n]", self.raw[max(0, m.start() - 40):m.start()].lower())[-1]
            if not NEGATION.search(clause):
                return Hit(m.start(), len(m.group(0)))
        return None

    def evidence(self, h: Optional[Hit]) -> Optional[Evidence]:
        if h is None:
            return None
        raw = self.raw
        s = raw.rfind("\n", 0, h.start + 1) + 1
        e = raw.find("\n", h.start)
        if e < 0:
            e = len(raw)
        ps = raw.rfind(". ", 0, h.start + 2)
        if ps >= 0 and ps + 2 > s:
            s = ps + 2
        pe = raw.find(". ", h.start + h.length)
        if 0 <= pe < e:
            e = pe + 1
        a, b, c = raw[s:h.start], raw[h.start:h.start + h.length], raw[h.start + h.length:e]
        if len(a) > 70:
            a = "…" + a[-70:]
        if len(c) > 90:
            c = c[:90] + "…"
        return Evidence(a, b, c)

    def near(self, h: Hit, before: int, after: int) -> str:
        return self.raw[max(0, h.start - before):h.start + after].lower()

    def side(self, h: Hit) -> Optional[str]:
        w = self.near(h, 60, 60)
        if re.search(r"\bright\b", w):
            return "R"
        if re.search(r"\bleft\b", w):
            return "L"
        return None


def analyze(raw: str) -> Analysis:
    n = _Note(raw)
    codes: list[Code] = []
    alerts: list[Alert] = []

    def add(type_, code, desc, h, kind=None, flag=None):
        codes.append(Code(type_, code, desc, n.evidence(h), kind, flag))

    # ---- Diagnoses ----
    dm = n.hit(r"type (2|ii) diabetes|\bt2dm\b|\bdm2\b")
    if dm:
        hyper = n.hit(r"hyperglycemi|poorly controlled|out of control")
        unc = n.hit(r"uncontrolled")
        if hyper:
            add("dx", "E11.65", "Type 2 diabetes mellitus with hyperglycemia", hyper, "chronic")
        elif unc:
            add("dx", "E11.9", "Type 2 diabetes mellitus without complications", dm, "chronic", "query")
            alerts.append(Alert(
                "dm-uncontrolled", "fix", '"Uncontrolled" diabetes needs a provider query',
                'ICD-10 guidelines treat "uncontrolled" as ambiguous. Ask the provider to document hyperglycemia '
                "or hypoglycemia so the right E11.6- code can be used.",
                'The note documents type 2 diabetes as "uncontrolled." Please clarify: is the patient hyperglycemic, '
                "hypoglycemic, or neither? Please update the note.",
                "Hyperglycemia", _sub_once(r"uncontrolled( per patient)?", "poorly controlled with hyperglycemia")))
        else:
            add("dx", "E11.9", "Type 2 diabetes mellitus without complications", dm, "chronic")
        ins = n.hit(r"insulin|glargine|lispro|aspart|detemir|degludec")
        if ins:
            add("dx", "Z79.4", "Long term (current) use of insulin", ins, "status")
        oral = n.hit(r"metformin|glipizide|glimepiride|glyburide|pioglitazone|sitagliptin")
        if oral:
            add("dx", "Z79.84", "Long term (current) use of oral hypoglycemic drugs", oral, "status")

    if h := n.hit(r"hypertension|\bhtn\b"):
        add("dx", "I10", "Essential (primary) hypertension", h, "chronic")
    if h := n.hit(r"hyperlipidemia|\bhld\b|high cholesterol|dyslipidemia"):
        add("dx", "E78.5", "Hyperlipidemia, unspecified", h, "chronic")
    ob = n.hit(r"obesity|\bobese\b")
    if ob:
        add("dx", "E66.9", "Obesity, unspecified", ob, "chronic")
    bmi = re.search(r"bmi\s*(?:of\s*)?(\d{2}(?:\.\d+)?)", raw, re.I)
    if bmi:
        v = float(bmi.group(1))
        if v < 20:
            z = "Z68.1"
        elif v < 40:
            z = f"Z68.{int(v)}"
        elif v < 45:
            z = "Z68.41"
        elif v < 50:
            z = "Z68.42"
        elif v < 60:
            z = "Z68.43"
        elif v < 70:
            z = "Z68.44"
        else:
            z = "Z68.45"
        if ob or n.hit(r"overweight"):
            add("dx", z, f"Body mass index {v:g}, adult", Hit(bmi.start(), len(bmi.group(0))), "status")
        else:
            alerts.append(Alert("bmi-alone", "tip", "BMI recorded without a weight diagnosis",
                                "A Z68 BMI code can only be reported alongside a provider-documented condition "
                                "such as obesity or overweight."))
    if h := n.hit(r"\bgerd\b|reflux"):
        add("dx", "K21.9", "Gastro-esophageal reflux disease without esophagitis", h, "chronic")
    if h := n.hit(r"hypothyroid"):
        add("dx", "E03.9", "Hypothyroidism, unspecified", h, "chronic")
    gad, anx = n.hit(r"generalized anxiety|\bgad\b"), n.hit(r"anxiety")
    if gad:
        add("dx", "F41.1", "Generalized anxiety disorder", gad, "chronic")
    elif anx:
        add("dx", "F41.9", "Anxiety disorder, unspecified", anx, "chronic")
    if h := n.hit(r"depression|depressive"):
        add("dx", "F32.A", "Depression, unspecified", h, "chronic")
    if h := n.hit(r"asthma"):
        add("dx", "J45.909", "Unspecified asthma, uncomplicated", h, "chronic")

    phar = n.hit(r"sore throat|pharyngitis")
    strep_test = n.hit(r"rapid strep|strep test|rapid antigen")
    if phar:
        pos = n.hit(r"(rapid strep|strep test)[^.\n]*\bpositive\b|strep pharyngitis|streptococcal")
        neg = n.has(r"(rapid strep|strep test)[^.\n]*\bnegative\b")
        if pos:
            add("dx", "J02.0", "Streptococcal pharyngitis", pos, "acute")
        elif neg:
            add("dx", "J02.9", "Acute pharyngitis, unspecified", phar, "acute")
        elif strep_test:
            add("dx", "J02.9", "Acute pharyngitis, unspecified", phar, "acute", "check")
            alerts.append(Alert("strep-result", "fix", "Strep test result is missing",
                                "The note says a rapid strep was done but not the result. A positive result "
                                "supports J02.0 instead of J02.9.",
                                "A rapid strep test was performed. Please document the result (positive or "
                                "negative) in the note."))
        else:
            add("dx", "J02.9", "Acute pharyngitis, unspecified", phar, "acute")
    uri = n.hit(r"upper respiratory infection|\buri\b|common cold")
    if uri:
        add("dx", "J06.9", "Acute upper respiratory infection, unspecified", uri, "acute")
    if h := n.hit(r"urinary tract infection|\buti\b"):
        add("dx", "N39.0", "Urinary tract infection, site not specified", h, "acute")
    cough = n.hit(r"cough")
    if cough and not uri and not phar:
        add("dx", "R05.9", "Cough, unspecified", cough, "acute")

    lbp, sci = n.hit(r"low back pain|lumbago|\blbp\b"), n.hit(r"sciatica")
    if lbp and sci:
        sent = n.near(sci, 80, 80)
        if re.search(r"\bright\b", sent):
            add("dx", "M54.41", "Lumbago with sciatica, right side", sci, "acute")
        elif re.search(r"\bleft\b", sent):
            add("dx", "M54.42", "Lumbago with sciatica, left side", sci, "acute")
        else:
            add("dx", "M54.4-", "Lumbago with sciatica, side not documented", sci, "acute", "incomplete")
            alerts.append(Alert("sciatica-side", "fix", "Sciatica needs a side",
                                "M54.4- requires laterality. Ask the provider to document right or left leg "
                                "(M54.41 or M54.42).",
                                "Low back pain with sciatica is documented without a side. Which leg is affected: "
                                "right, left, or both? Please update the note.",
                                "Left leg", _sub_once(r"down the leg", "down the left leg")))
    elif lbp:
        add("dx", "M54.50", "Low back pain, unspecified", lbp, "acute")

    sprain = n.hit(r"ankle sprain|sprained (his |her |their |the )?(right |left )?ankle")
    if sprain:
        sd = n.side(sprain)
        if sd == "R":
            add("dx", "S93.401A", "Sprain of unspecified ligament of right ankle, initial encounter", sprain, "acute")
        elif sd == "L":
            add("dx", "S93.402A", "Sprain of unspecified ligament of left ankle, initial encounter", sprain, "acute")
        else:
            add("dx", "S93.409A", "Sprain of unspecified ligament of unspecified ankle, initial encounter",
                sprain, "acute", "check")
            alerts.append(Alert("ankle-side", "fix", "Ankle sprain needs a side",
                                "Payers often deny unspecified laterality. Ask the provider to document right "
                                "or left ankle.",
                                "The ankle sprain is documented without a side. Is it the right or left ankle? "
                                "Please update the note."))
    lac = n.hit(r"laceration")
    if lac and re.search(r"\b(hand|palm)\b", raw[max(0, lac.start - 60):lac.start + 80], re.I):
        sd = n.side(lac)
        if sd == "R":
            add("dx", "S61.411A", "Laceration without foreign body of right hand, initial encounter", lac, "acute")
        elif sd == "L":
            add("dx", "S61.412A", "Laceration without foreign body of left hand, initial encounter", lac, "acute")
        else:
            add("dx", "S61.419A", "Laceration without foreign body of unspecified hand, initial encounter",
                lac, "acute", "check")

    # ---- Procedures ----
    if h := n.hit(r"(a1c|hemoglobin a1c)[^.\n]*(in office|point[- ]of[- ]care|\bpoc\b)|(\bpoc\b|point[- ]of[- ]care)[^.\n]*a1c"):
        add("cpt", "83036", "Hemoglobin A1c, in-office", h)
    if strep_test and re.search(r"(in office|performed|today)", raw[strep_test.start:strep_test.start + 60], re.I):
        add("cpt", "87880", "Rapid strep antigen test (Group A), direct optical", strep_test)
    if h := n.hit(r"venipuncture|blood draw|labs drawn|drawn today"):
        add("cpt", "36415", "Routine venipuncture", h)
    ecg = n.hit(r"\b(ecg|ekg)\b[^.\n]*(performed|obtained|in office|today)")
    if ecg:
        add("cpt", "93000", "Electrocardiogram with interpretation and report", ecg)
    if h := n.hit(r"(urine dip|dipstick|urinalysis)[^.\n]*(in office|performed|today)"):
        add("cpt", "81002", "Urinalysis, non-automated, without microscopy", h)
    xr = n.hit(r"x-?ray[^.\n]*ankle|ankle[^.\n]*x-?ray")
    if xr:
        seg = raw[xr.start:xr.start + 80]
        if re.search(r"\b(3|three)\s*views\b", seg, re.I):
            add("cpt", "73610", "X-ray of ankle, complete, minimum of 3 views", xr)
        elif re.search(r"\b(2|two)\s*views\b", seg, re.I):
            add("cpt", "73600", "X-ray of ankle, 2 views", xr)
        else:
            add("cpt", "7360-", "X-ray of ankle, number of views not documented", xr, None, "incomplete")
            alerts.append(Alert("xray-views", "fix", "X-ray views are missing",
                                "73600 (2 views) and 73610 (3+ views) pay differently. Document how many views "
                                "were taken.",
                                "An ankle x-ray is documented without the number of views. How many views were taken?"))
    repair = n.hit(r"simple repair|sutured|sutures|stitches")
    minor = False
    if lac and repair:
        minor = True
        cm = re.search(r"(\d+(?:\.\d+)?)\s*cm\b", raw, re.I)
        if cm:
            v = float(cm.group(1))
            c = ("12001", "2.5 cm or less") if v <= 2.5 else ("12002", "2.6 to 7.5 cm") if v <= 7.5 \
                else ("12004", "7.6 to 12.5 cm") if v <= 12.5 else None
            if c:
                add("cpt", c[0], "Simple repair of wound, extremities incl. hands, " + c[1],
                    Hit(cm.start(), len(cm.group(0))))
        else:
            add("cpt", "1200-", "Simple wound repair, length not documented", repair, None, "incomplete")
            alerts.append(Alert("lac-length", "fix", "Laceration length is missing",
                                "Repair codes (12001-12007) are chosen by total length in centimeters. Without it "
                                "the repair can't be billed.",
                                "The hand laceration repair is documented without a length. Please add the total "
                                "length repaired, in centimeters.",
                                "2.0 cm", _sub_once(r"closed with simple repair", "closed with simple repair, length 2.0 cm")))
    tdap = n.hit(r"\btdap\b[^.\n]*(given|administered|today)")
    if tdap:
        add("cpt", "90715", "Tdap vaccine, 7 years or older, intramuscular", tdap)
        add("cpt", "90471", "Immunization administration, first vaccine", tdap)
        add("dx", "Z23", "Encounter for immunization", tdap, "status")

    # ---- MDM (2021+ office E/M, simplified: 2 of 3 elements) ----
    dx = [c for c in codes if c.type == "dx"]
    chronic = sum(c.kind == "chronic" for c in dx)
    acute = sum(c.kind == "acute" for c in dx)
    exac = chronic > 0 and n.has(r"not at goal|worsen|uncontrolled|poorly controlled|exacerbat|progress|up from")
    p_lvl, p_why = 1, "One minor problem"
    if exac:
        p_lvl, p_why = 3, "Chronic illness with exacerbation or not at goal"
    elif chronic >= 2:
        p_lvl, p_why = 3, f"{chronic} stable chronic illnesses"
    elif chronic == 1:
        p_lvl, p_why = 2, "1 stable chronic illness"
    elif acute >= 1:
        p_lvl, p_why = 2, "Acute, uncomplicated illness"
    if not dx:
        p_lvl, p_why = 1, "No problem identified"

    tests = [r"a1c", r"\bbmp\b|basic metabolic", r"\bcmp\b|comprehensive metabolic", r"lipid panel", r"\bcbc\b",
             r"\btsh\b", r"urinalysis|urine dip|\bua\b", r"rapid strep|strep test", r"x-?ray|\bmri\b|\bct scan\b"]
    if not ecg:
        tests.append(r"\b(ecg|ekg)\b")
    count = sum(1 for t in tests if n.hit(t))
    if n.has(r"independent historian|outside records|records from"):
        count += 1
    d_lvl = 3 if count >= 3 else 2 if count == 2 else 1
    d_why = "No tests ordered or reviewed" if count == 0 else f"{count} test{'' if count == 1 else 's'} ordered or reviewed"

    rx = n.has(r"\b(start|started|starting|increase|increased|decrease|decreased|titrate|adjust|adjusted|prescribe|"
               r"prescribed|refill|continue|continued)\b[^.\n]*(\d+\s*(mg|units|mcg)|insulin|metformin|lisinopril|amoxicillin)")
    otc = n.has(r"\b(otc|over the counter|ibuprofen|acetaminophen)\b")
    r_lvl = 3 if rx else 2 if otc else 1
    r_why = "Prescription drug management" if rx else "Over-the-counter drugs" if otc else "Minimal risk"

    mdm = sorted([p_lvl, d_lvl, r_lvl], reverse=True)[1]
    is_new = n.has(r"new patient")
    em_codes = [None, "99202", "99203", "99204", "99205"] if is_new else [None, "99212", "99213", "99214", "99215"]
    mdm_code = em_codes[mdm]
    em, basis = mdm_code, f"Based on medical decision-making ({LEVEL_NAMES[mdm]})."
    tm = re.search(r"total time[^\d]{0,40}(\d+)\s*min", raw, re.I)
    if tm:
        mins = int(tm.group(1))
        thresholds = [(60, 4), (45, 3), (30, 2), (15, 1)] if is_new else [(40, 4), (30, 3), (20, 2), (10, 1)]
        level = next((lv for m, lv in thresholds if mins >= m), None)
        time_code = em_codes[level] if level else None
        if time_code:
            if time_code > mdm_code:
                em, basis = time_code, f"Based on {mins} minutes total time, which beats MDM ({mdm_code})."
            else:
                basis += f" Time ({mins} min) supports only {time_code}, so MDM is used."

    if minor:
        alerts.append(Alert("mod-25", "tip", "Bill the visit only if it was separate from the repair",
                            "The decision to repair is included in the repair code. Bill the office visit with "
                            "modifier 25 only if a separate problem was also evaluated and documented."))
    if not is_new and chronic > 0:
        alerts.append(Alert("g2211", "tip", "Consider add-on G2211 for Medicare patients",
                            "If you are the continuing focal point for this patient's ongoing care, Medicare allows "
                            "the visit-complexity add-on G2211 with the office visit."))
    if not dx:
        alerts.append(Alert("no-dx", "fix", "No billable diagnosis found",
                            "Every claim needs at least one diagnosis code. Document the assessment for this visit."))

    return Analysis(codes, alerts, em, is_new, basis, minor,
                    [MdmElement("Problems", p_lvl, p_why), MdmElement("Data", d_lvl, d_why),
                     MdmElement("Risk", r_lvl, r_why)])


def apply_answer(note: str, alert_id: str) -> str:
    """Apply the demo provider answer for one alert and return the updated note."""
    for a in analyze(note).alerts:
        if a.id == alert_id:
            if a.patch is None:
                raise ValueError(f"Alert {alert_id!r} has no sample answer; the provider must edit the note.")
            return a.patch(note)
    raise KeyError(f"No open alert {alert_id!r} for this note.")


def superbill_text(note: str, visit_label: str = "Visit") -> str:
    """Plain-text superbill for handing to the coder."""
    r = analyze(note)
    lines = [f"SUPERBILL · {visit_label}", "", f"Office visit: {r.em}", f"  {r.basis}", "", "Diagnoses (ICD-10-CM):"]
    lines += [f"  {c.code:<9} {c.desc}" for c in r.codes if c.type == "dx"]
    lines += ["", "Procedures (CPT):"]
    lines += [f"  {c.code:<9} {c.desc}" for c in r.codes if c.type == "cpt"] or ["  none"]
    if not r.ready_for_coder:
        lines += ["", "NOT READY: open documentation gaps:"] + [f"  - {a.title}" for a in r.alerts if a.sev == "fix"]
    lines += ["", "Suggestions only. A certified coder reviews and signs off."]
    return "\n".join(lines)
