"""Section classes for NHAI Highway CAD drawings (TCS, Plan & Profile, Road Furniture,
Highway Bridge / VUP / Culvert GADs, and ROB/RUB GADs) and the title words that signal them.

Order matters: the first matching rule wins, so specific phrases come before
generic ones ("LONGITUDINAL SECTION OF ROAD" is a profile, not a section;
"KEY PLAN" is a key_plan, not a plan).
"""
import re

CLASSES = {
    "view_cross_section": "Highway Typical Cross Section (TCS) diagram showing carriageway, shoulders, median, crust slopes, and ROW",
    "view_elevation": "Elevation or half sectional elevation of a bridge, VUP, LVUP, culvert, gantry, or ROB/RUB",
    "view_plan": "Plan view: horizontal alignment plan, bridge/culvert plan, junction layout, or traffic diversion plan",
    "view_section": "Structural cross or longitudinal section (abutment, pier, retaining wall, drain, U-trough)",
    "view_profile": "Longitudinal profile (L-section) of highway / service road / drain with FRL, OGL, chainage & level band",
    "view_detail": "Detail sketch: crash barrier, kerb, expansion joint, drainage chute, gantry/signage, weeping holes, sump",
    "key_plan": "Key plan, location plan, index plan, or site layout",
    "table": "Ruled table: pavement crust composition, TCS applicability chainages, curve details, hydraulic particulars, BOQ/legend",
    "bore_log": "Geotechnical bore log / soil strata log (BH-1, SBC, N-value)",
    "notes": "General notes, design specifications, IRC/MoRTH references, camber/material notes, or instructions",
    "certificate": "Certificate / undertaking paragraph",
    "signature_block": "Approval / signature block (Drawn, Designed, Checked, Approved, Team Leader, PD, AE/IE, or Railway officials)",
    "title_block": "Drawing title block: NHAI / MoRTH / Consultant, project name, NH package, drawing title, drawing no., scale",
    "info_box": "Small boxed metadata: chainage span, TCS type badge, benchmark/TBM coordinates, north arrow box, LC details",
    "sheet_mark": "Sheet/part marker label: TCS-1, TYPE-I, TYPICAL CROSS SECTION, GENERAL ARRANGEMENT, STAGE-I ...",
    "caption": "Stand-alone caption or label that belongs to no section",
}

RULES = [
    (r"^\s*(TCS[-\s]*[IVX0-9A-Z]+|TYPICAL\s+CROSS[-\s]*SECTION|GAD|TAD|GENERAL\s+ARRANGEMENT|TEMPORARY\s+ARRANGEMENT)\s*$", "sheet_mark"),
    (r"\bTYPICAL\s+CROSS[-\s]*SECTION|\bTCS[-\s]*\d+|\bCROSS[-\s]*SECTION\s+FOR\b|\b(2|4|6|8)[-\s]*LANE\s+(WITH|DIVIDED|CARRIAGEWAY|EXPRESSWAY)", "view_cross_section"),
    (r"\bBORE\s*(LOG|HOLE)|\bSOIL\s+(PROFILE|STRATA|DATA)", "bore_log"),
    (r"\bCERTIFICATE\b", "certificate"),
    (r"\bSIGNATURE\s+BLOCK\b", "signature_block"),
    (r"\bPAVEMENT\s+(CRUST|COMPOSITION|DESIGN)|\bCRUST\s+(DETAILS?|COMPOSITION|THICKNESS)|\bCHAINAGE\s+DETAILS?|\bAPPLICABLE\s+(CHAINAGE|STRETCH)|\bCURVE\s+DETAILS?|\bALIGNMENT\s+(DATA|SCHEDULE)|\bSETTING\s+OUT|\bALTERATION\s+TABLE|\bHYDRAULIC|\bTRACK\s+DETAILS|\bDEPTH\s+OF\s+CONSTRUCTION|\bGRADE\s+OF\s+CONCRETE|\bBASE\s+PRESSURE|\bLC\s+DETAILS|\bSCHEDULE\b|\bTABLE\b|\bLEGEND\b", "table"),
    (r"\bKEY\s+PLAN|\bLOCATION\s+PLAN|\bSITE\s+PLAN|\bINDEX\s+PLAN|\bSTRIP\s+PLAN", "key_plan"),
    (r"\bLONGITUDINAL\s+(SECTION|PROFILE)\s*(OF|ALONG)?\s*(THE\s+)?(ROAD|HIGHWAY|MCW|SERVICE\s+ROAD|DRAIN|APPROACH)?|\bL[-.\s]?SECTION\b|\bPROFILE\b|\bDESIGN\s+PROFILE|\bF\.?R\.?L\.?\s+AND\s+O\.?G\.?L", "view_profile"),
    (r"\bNOTES?\b|\bSPECIFICATIONS?\b|\bREFERENCES?\b|\bGENERAL\s+NOTES|\bPAVEMENT\s+NOTES|\bSAFETY\s+NOTES|\bSTANDARD\s+OF\s+LOADING|\bMETHODOLOGY", "notes"),
    (r"\bTRAFFIC\s+DIVERSION|\bDIVERSION\s+PLAN|\bJUNCTION\s+(PLAN|LAYOUT)|\bINTERCHANGE\s+PLAN|\bSIGNAGE\s+LAYOUT|\bROAD\s+MARKING\s+PLAN", "view_plan"),
    (r"\bCRASH\s+BARRIER|\bGUARD\s*RAIL|\bGANTRY|\bCHEVRON|\bDELINEATOR|\bKERB|\bDRAIN(AGE)?\s+CHUTE|\bRETAINING\s+WALL|\bRE\s+WALL|\bEXPANSION\s+JOINT|\bSUMP|\bWATER\s*PROOFING|\bCRIBS?\s+STAG|\bDETAILS?\b|\bSCHEME\b|\bARRANGEMENT\b|\bTYPICAL\b", "view_detail"),
    (r"\bELEVATION\b", "view_elevation"),
    (r"\bCROSS[-\s]*SECTION\b|\bX[-\s]*SECTION", "view_cross_section"),
    (r"\bSECTION(AL)?\b", "view_section"),
    (r"\bPLAN\b", "view_plan"),
]
RULES = [(re.compile(p, re.I), c) for p, c in RULES]

# Words that make a line a candidate section title
TITLE_RE = re.compile(
    r"TYPICAL\s+CROSS|\bTCS[-\s]*\d+|ELEVATION|\bPLAN\b|SECTION|PROFILE|L[-.\s]?SECTION|DETAILS?\b|"
    r"TABLE|NOTES?\b|CERTIFICATE|KEY\s+PLAN|BORE|SPECIFICATION|REFERENCE|PAVEMENT|CRUST|CARRIAGEWAY|"
    r"CURVE\s+DATA|SIGNAGE|ROAD\s+FURNITURE|CRASH\s+BARRIER|GANTRY|LEGEND|SCHEDULE|DIVERSION|"
    r"ALIGNMENT|CHAINAGE|SIGNATURE|AUTHORITY|PROJECT\s+TITLE",
    re.I,
)

# Lines that contain title words but are inside-drawing callouts or prose sentences, not section titles
NOT_TITLE_RE = re.compile(
    r"^\d+[.)]\s|\bSHALL\b|\bTO BE\b|\bAS PER\b(?!.*\bTABLE\b)|=|\bLEVEL\s*[:@]?\s*\d|\bM\s*$|^\(?(DRG|DRAWING)\b|"
    r"\bIS\b.*\bOF\b.*\bTHE\b|C/L\b|\bCL\b OF|\bEXG\.?$|^PRO\.?\s|\bTHICK|\bMM\b|\bDIA\b|\bNOS?\b\.?\s*\d|"
    r"\bWITH\b.*\bAND\b|\bRAIL\s+LEVEL|\bSEE\b|\bREFER\b|\bIN\s+LIEU\b|"
    r"^[A-Z]{2,5}\s*-\s*[A-Z]{2,5}\s+SECTION|\bPRESCRIBED\b|\bDULY\b|\bWHICH\b|"
    r"^\d+(\.\d+)?\s*(M|MM|KM|%)\b",
    re.I,
)

STAGE_RE = re.compile(r"^(STAGE|PHASE|TCS|TYPE)\s*[-:]?\s*([IVX0-9]+([A-Z])?)(\s*(&|AND)\s*([IVX0-9]+))?\s*$", re.I)


def classify_title(t):
    for rx, c in RULES:
        if rx.search(t):
            return c
    return "view_detail"


def is_stage_label(t):
    return bool(STAGE_RE.match(t.strip(" :")))
