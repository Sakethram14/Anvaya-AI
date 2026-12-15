"""Reference dictionaries used by normalisation and matching.

These are real-world lookup tables, written independently of the synthetic data
generator (src/data_generation/vocab.py holds the generator's own, smaller noise
lists). Production code must not import the generator: matching rules tuned to the
generator's exact vocabulary would make the evaluation circular.
tests/test_normalization.py only checks that these tables COVER the generator's
noise, which is the compatibility we need.
"""

from __future__ import annotations

# Titles and honorifics removed from names (English, Hindi, Tamil usage).
# Deliberately excluded: "sri" (part of names such as "Sri Devi"), "selvi" (a given name),
# "kumari" (often a middle name; see OPTIONAL_NAME_TOKENS), "md" (short for Mohammed).
HONORIFICS = frozenset({
    "mr", "mrs", "ms", "miss", "mx", "dr", "prof", "master", "baby", "late", "capt", "col",
    "smt", "shri", "shrimati", "srimati", "km", "kum", "thiru", "thirumathi", "tmt", "selvan",
    "janab", "sardar",
})

# Name parts that are optional or generic and must not, on their own, distinguish two
# people (used by the twin rule): middle names, gender suffixes, respect suffixes.
OPTIONAL_NAME_TOKENS = frozenset({
    "kumar", "kumari", "devi", "rani", "bai", "prasad", "chandra", "mohan", "raj", "lal", "nath",
    "babu", "bhai", "ben", "ammal", "amma", "begum", "bibi",
})

# Canonical given name -> common short forms and nicknames.
NICKNAMES: dict[str, list[str]] = {
    "venkatesh": ["venkat", "venky"], "venkataraman": ["venkat"],
    "balasubramanian": ["bala", "balu"], "subramanian": ["subbu", "subu", "mani"],
    "srinivasan": ["srini", "seenu", "cheenu"], "srinivas": ["srini", "seenu", "cheenu"],
    "ramakrishnan": ["ramki"], "gopalakrishnan": ["gopal", "gopi"],
    "rajesh": ["raju"], "rajendra": ["raju"], "ramesh": ["ramu"], "ramachandran": ["ramu"],
    "vijayalakshmi": ["viji"], "rajalakshmi": ["raji"], "bhagyalakshmi": ["bhagya"],
    "mohammed": ["mohd", "md"], "muhammad": ["mohd", "md"],
    "christopher": ["chris"], "robert": ["bob", "rob", "bobby"], "joseph": ["joe"],
    "elizabeth": ["liz", "beth", "lizzy"], "abhishek": ["abhi"], "gayathri": ["gayu"],
    "keerthana": ["keerthi"], "deepak": ["deepu"], "krishna": ["kittu", "krish"],
    "krishnan": ["krish", "kittu"], "satyanarayana": ["satya"], "sathyanarayana": ["sathya"],
    "narayanan": ["narayan"], "sundaram": ["sundar"], "mahesh": ["mahi"], "nikhil": ["nikki"],
    "vijay": ["viju"], "sanjay": ["sanju"], "manoj": ["manu"], "suresh": ["suri"],
    "kavitha": ["kavi"], "kavita": ["kavi"],
}

# Address abbreviations (lower case) -> full word.
ADDRESS_ABBREVIATIONS = {
    "rd": "road", "st": "street", "str": "street", "ngr": "nagar", "mn": "main", "cr": "cross",
    "crs": "cross", "x": "cross", "lyt": "layout", "col": "colony", "colny": "colony",
    "ave": "avenue", "av": "avenue", "sec": "sector", "sect": "sector", "apt": "apartment",
    "apts": "apartments", "appt": "apartment", "opp": "opposite", "nr": "near", "bldg": "building",
    "flr": "floor", "fl": "floor", "blk": "block", "ext": "extension", "extn": "extension",
    "mkt": "market", "stn": "station", "jn": "junction", "jnc": "junction", "ln": "lane",
    "soc": "society", "hsg": "housing", "vill": "village", "vlg": "village", "dist": "district",
    "tq": "taluk", "tal": "taluka", "ph": "phase", "gdn": "garden", "hosp": "hospital",
    "bazar": "bazaar", "bzr": "bazaar", "govt": "government", "sch": "school", "tmpl": "temple",
    "pkt": "pocket", "enclv": "enclave", "mg": "mahatma gandhi",
}

# Filler words that describe position, not place.
ADDRESS_FILLER = frozenset({"near", "opposite", "behind", "beside", "next", "to", "off"})

# Former or alternate city names -> current name (single words only).
CITY_RENAMES = {
    "madras": "chennai", "bombay": "mumbai", "calcutta": "kolkata", "bangalore": "bengaluru",
    "mysore": "mysuru", "poona": "pune", "gurgaon": "gurugram", "allahabad": "prayagraj",
    "cochin": "kochi", "trivandrum": "thiruvananthapuram", "pondicherry": "puducherry",
    "pondy": "puducherry", "baroda": "vadodara", "benares": "varanasi", "banaras": "varanasi",
    "cawnpore": "kanpur", "simla": "shimla", "mangalore": "mangaluru", "belgaum": "belagavi",
    "hubli": "hubballi", "trichy": "tiruchirappalli", "tiruchi": "tiruchirappalli",
    "tuticorin": "thoothukudi", "calicut": "kozhikode", "quilon": "kollam",
    "alleppey": "alappuzha", "vizag": "visakhapatnam", "gauhati": "guwahati",
    "tanjore": "thanjavur", "gulbarga": "kalaburagi", "bellary": "ballari",
    "shimoga": "shivamogga", "tumkur": "tumakuru", "bijapur": "vijayapura",
    "conjeevaram": "kanchipuram",
}

GENDER_MAP = {"m": "M", "male": "M", "man": "M", "f": "F", "female": "F", "woman": "F",
              "o": "O", "other": "O", "t": "O", "transgender": "O", "u": "U", "unknown": "U"}

# Day-first and month-first numeric formats per source system, used as a hint when the
# API receives a record "on behalf of" a known source (see ApiAdapter).
SOURCE_DOB_FORMATS = {
    "hospital": "%Y-%m-%d", "clinic": "%d/%m/%Y", "lab": "%m-%d-%Y",
    "pharmacy": "%d-%m-%Y", "tpa": "%d-%b-%Y",
}
