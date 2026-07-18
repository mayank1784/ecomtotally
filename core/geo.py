"""Indian state <-> GST state-code helpers.

Two jobs:
  1. Derive a company's home state from its GSTIN (first 2 digits = state code).
  2. Canonicalize the many casings of a state name found in marketplace reports
     ("KARNATAKA", "karnataka", "Karnataka") to the exact name Tally/GST expects,
     so PLACEOFSUPPLY / STATENAME match the reference XML byte-for-byte.
"""

from __future__ import annotations

import re

# GST state code -> canonical Tally state name.
STATE_CODE_TO_NAME: dict[str, str] = {
    "01": "Jammu & Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    # Codes 25 & 26 both map to the single merged UT name Tally lists (the old
    # standalone "Daman & Diu" is gone after the 2020 merger).
    "25": "Dadra & Nagar Haveli and Daman & Diu",
    "26": "Dadra & Nagar Haveli and Daman & Diu",
    "27": "Maharashtra",
    "28": "Andhra Pradesh",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman & Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",  # new AP code
    "38": "Ladakh",
    "97": "Other Territory",
}

# The 36 names above are exactly Tally's state/UT list. Marketplace reports use
# many spellings/abbreviations for each; every variant here resolves to the Tally
# name. Keys are matched after normalization (upper, AND->&, spacing collapsed),
# so "TAMIL NADU"/"Tamil Nadu"/"TAMILNADU" all hit the same entry.
_ALIASES: dict[str, str] = {
    # --- states ---
    "AP": "Andhra Pradesh", "ANDHRAPRADESH": "Andhra Pradesh",
    "ARUNACHALPRADESH": "Arunachal Pradesh",
    "CHATTISGARH": "Chhattisgarh", "CHHATISGARH": "Chhattisgarh",
    "CHATISGARH": "Chhattisgarh", "CHHATTISGARH": "Chhattisgarh",
    "GUJRAT": "Gujarat",
    "HIMACHALPRADESH": "Himachal Pradesh", "HP": "Himachal Pradesh",
    "JHARKAND": "Jharkhand",
    "KERELA": "Kerala",
    "MADHYAPRADESH": "Madhya Pradesh", "MP": "Madhya Pradesh",
    "MAHARASTRA": "Maharashtra",
    "ORISSA": "Odisha",
    "RAJSTHAN": "Rajasthan",
    "TAMILNADU": "Tamil Nadu", "TN": "Tamil Nadu",
    "TELENGANA": "Telangana", "TELANGNA": "Telangana", "TELANAGANA": "Telangana",
    "UTTARPRADESH": "Uttar Pradesh", "UP": "Uttar Pradesh",
    "UTTARANCHAL": "Uttarakhand", "UTTARAKAND": "Uttarakhand",
    "WESTBENGAL": "West Bengal", "WB": "West Bengal",
    # --- union territories ---
    "ANDAMAN & NICOBAR": "Andaman & Nicobar Islands",
    "ANDAMAN & NICOBAR ISLAND": "Andaman & Nicobar Islands",
    "A & N ISLANDS": "Andaman & Nicobar Islands",
    "ANDAMAN NICOBAR": "Andaman & Nicobar Islands",
    "NEW DELHI": "Delhi", "NCT OF DELHI": "Delhi", "DELHI NCT": "Delhi",
    "J & K": "Jammu & Kashmir", "JAMMU KASHMIR": "Jammu & Kashmir",
    "LEH LADAKH": "Ladakh", "LEH-LADAKH": "Ladakh", "LEH": "Ladakh",
    "LAKSHWADEEP": "Lakshadweep", "LAKHSADWEEP": "Lakshadweep",
    "PONDICHERRY": "Puducherry", "PUDUCHERI": "Puducherry", "PONDY": "Puducherry",
    "CHANDIGARGH": "Chandigarh",
    # Daman/Diu/DNH all merged into one UT in Tally (no standalone "Daman & Diu").
    "DAMAN": "Dadra & Nagar Haveli and Daman & Diu",
    "DIU": "Dadra & Nagar Haveli and Daman & Diu",
    "DAMAN & DIU": "Dadra & Nagar Haveli and Daman & Diu",
    "DADRA & NAGAR HAVELI": "Dadra & Nagar Haveli and Daman & Diu",
    "DADAR NAGAR HAVELI": "Dadra & Nagar Haveli and Daman & Diu",
    "DNH": "Dadra & Nagar Haveli and Daman & Diu",
    "DNHDD": "Dadra & Nagar Haveli and Daman & Diu",
    "THE DADRA & NAGAR HAVELI & DAMAN & DIU": "Dadra & Nagar Haveli and Daman & Diu",
}


def _norm(s: str) -> str:
    """Normalise a state string for matching: upper, 'AND'->'&', spaced '&',
    punctuation/whitespace collapsed. 'Jammu & Kashmir', 'JAMMU AND KASHMIR' and
    'jammu&kashmir' all normalise identically."""
    s = str(s).upper().replace(".", " ").replace(",", " ")
    s = re.sub(r"\bAND\b", "&", s)
    s = s.replace("&", " & ")
    return re.sub(r"\s+", " ", s).strip()


# Every Tally name (normalised) + every alias (normalised) -> exact Tally name.
_CANON_BY_NORM = {_norm(name): name for name in STATE_CODE_TO_NAME.values()}
_CANON_BY_NORM.update({_norm(k): v for k, v in _ALIASES.items()})


def home_state_from_gstin(gstin: str) -> str:
    """First two chars of the GSTIN are the GST state code."""
    if not gstin or len(gstin) < 2:
        raise ValueError(f"Cannot derive state from GSTIN {gstin!r}")
    code = gstin[:2]
    try:
        return STATE_CODE_TO_NAME[code]
    except KeyError:
        raise ValueError(f"Unknown GST state code {code!r} in GSTIN {gstin!r}")


def canonical_state(raw: str) -> str:
    """Map an arbitrary report state string to the exact Tally state/UT name.

    Falls back to a title-cased version if unrecognised (surfaced for review, but
    never crashes the pipeline).
    """
    if raw is None:
        return ""
    n = _norm(raw)
    if n == "":
        return ""
    return _CANON_BY_NORM.get(n) or str(raw).strip().title()


# canonical state name -> its GST state code. Where two codes share a name
# (25/26 merged UT; 28/37 Andhra Pradesh) the FIRST code wins, so the mapping is
# deterministic and stable — it only needs to be a short, unique-per-state token
# for aggregated voucher numbers, not a filing code.
_NAME_TO_CODE: dict[str, str] = {}
for _code, _name in STATE_CODE_TO_NAME.items():
    _NAME_TO_CODE.setdefault(_name, _code)


def state_code(state_name: str) -> str:
    """Canonical state name -> 2-digit GST state code (e.g. 'West Bengal' -> '19').

    Used to build compact, stable per-state voucher numbers. Unknown names fall
    back to '00' so numbering never crashes (the name is surfaced elsewhere)."""
    return _NAME_TO_CODE.get(canonical_state(state_name), "00")
