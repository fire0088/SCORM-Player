"""SCORM 1.2 CMI data model.

Implements element permissions (read-only / write-only / read-write), data-type
validation, controlled vocabularies, array collections with ``_count`` and
``_children``, and the SCORM 1.2 error codes. This is what separates a player
from a key/value store that happens to accept ``cmi.*`` strings.
"""
from __future__ import annotations

import re
from typing import Optional

# ---------------------------------------------------------------- errors
NO_ERROR = "0"
GENERAL_EXCEPTION = "101"
INVALID_ARGUMENT = "201"
ELEMENT_CANNOT_HAVE_CHILDREN = "202"
ELEMENT_NOT_AN_ARRAY = "203"
NOT_INITIALIZED = "301"
NOT_IMPLEMENTED = "401"
ELEMENT_IS_KEYWORD = "402"
ELEMENT_IS_READ_ONLY = "403"
ELEMENT_IS_WRITE_ONLY = "404"
INCORRECT_DATA_TYPE = "405"

ERROR_STRINGS = {
    NO_ERROR: "No error",
    GENERAL_EXCEPTION: "General exception",
    INVALID_ARGUMENT: "Invalid argument error",
    ELEMENT_CANNOT_HAVE_CHILDREN: "Element cannot have children",
    ELEMENT_NOT_AN_ARRAY: "Element not an array - cannot have count",
    NOT_INITIALIZED: "Not initialized",
    NOT_IMPLEMENTED: "Not implemented error",
    ELEMENT_IS_KEYWORD: "Invalid set value, element is a keyword",
    ELEMENT_IS_READ_ONLY: "Element is read only",
    ELEMENT_IS_WRITE_ONLY: "Element is write only",
    INCORRECT_DATA_TYPE: "Incorrect data type",
}

RO, WO, RW = "ro", "wo", "rw"

# ---------------------------------------------------------------- types
TIMESPAN = re.compile(r"^\d{2,4}:\d{2}:\d{2}(\.\d{1,2})?$")
TIME = re.compile(r"^\d{2}:\d{2}:\d{2}(\.\d{1,2})?$")
IDENT = re.compile(r"^[\w\-.:@/]{1,255}$")
DECIMAL = re.compile(r"^-?\d+(\.\d+)?$")


class DataType:
    def __init__(self, name, validator, maxlen=None):
        self.name = name
        self.validator = validator
        self.maxlen = maxlen

    def check(self, value: str) -> bool:
        if self.maxlen is not None and len(value) > self.maxlen:
            return False
        return self.validator(value)


def _vocab(*allowed):
    s = set(allowed)
    return DataType("CMIVocabulary(" + ",".join(allowed) + ")", lambda v: v in s)


CMIString255 = DataType("CMIString255", lambda v: True, 255)
CMIString4096 = DataType("CMIString4096", lambda v: True, 4096)
CMIDecimal = DataType("CMIDecimal", lambda v: bool(DECIMAL.match(v)))
CMIBlankDecimal = DataType("CMIDecimal",
                           lambda v: v == "" or bool(DECIMAL.match(v)))
CMIInteger = DataType("CMIInteger", lambda v: v.isdigit())
CMITimespan = DataType("CMITimespan", lambda v: bool(TIMESPAN.match(v)))
CMITime = DataType("CMITime", lambda v: bool(TIME.match(v)))
CMIIdentifier = DataType("CMIIdentifier", lambda v: bool(IDENT.match(v)), 255)
CMIFeedback = DataType("CMIFeedback", lambda v: True, 255)
CMIAny = DataType("CMIString", lambda v: True, 4096)

STATUS = _vocab("passed", "completed", "failed", "incomplete",
                "browsed", "not attempted")
EXIT = _vocab("time-out", "suspend", "logout", "")
ENTRY = _vocab("ab-initio", "resume", "")
CREDIT = _vocab("credit", "no-credit")
MODE = _vocab("browse", "normal", "review")
RESULT = DataType(
    "CMIResult",
    lambda v: v in ("correct", "wrong", "unanticipated", "neutral")
    or bool(DECIMAL.match(v)))
INTERACTION_TYPE = _vocab("true-false", "choice", "fill-in", "matching",
                          "performance", "likert", "sequencing", "numeric")
TL_ACTION = _vocab("exit,message", "exit,no message",
                   "continue,message", "continue,no message", "")

# ---------------------------------------------------------------- schema
# key -> (permission, datatype)
SCALARS = {
    "cmi.core.student_id": (RO, CMIIdentifier),
    "cmi.core.student_name": (RO, CMIString255),
    "cmi.core.lesson_location": (RW, CMIString255),
    "cmi.core.credit": (RO, CREDIT),
    "cmi.core.lesson_status": (RW, STATUS),
    "cmi.core.entry": (RO, ENTRY),
    "cmi.core.score.raw": (RW, CMIBlankDecimal),
    "cmi.core.score.min": (RW, CMIBlankDecimal),
    "cmi.core.score.max": (RW, CMIBlankDecimal),
    "cmi.core.total_time": (RO, CMITimespan),
    "cmi.core.lesson_mode": (RO, MODE),
    "cmi.core.exit": (WO, EXIT),
    "cmi.core.session_time": (WO, CMITimespan),
    "cmi.suspend_data": (RW, CMIString4096),
    "cmi.launch_data": (RO, CMIString4096),
    "cmi.comments": (RW, CMIString4096),
    "cmi.comments_from_lms": (RO, CMIString4096),
    "cmi.student_data.mastery_score": (RO, CMIBlankDecimal),
    "cmi.student_data.max_time_allowed": (RO, CMITimespan),
    "cmi.student_data.time_limit_action": (RO, TL_ACTION),
    "cmi.student_preference.audio": (RW, CMIInteger),
    "cmi.student_preference.language": (RW, CMIString255),
    "cmi.student_preference.speed": (RW, CMIInteger),
    "cmi.student_preference.text": (RW, CMIInteger),
}

CHILDREN = {
    "cmi.core._children":
        "student_id,student_name,lesson_location,credit,lesson_status,entry,"
        "score,total_time,lesson_mode,exit,session_time",
    "cmi.core.score._children": "raw,min,max",
    "cmi.objectives._children": "id,score,status",
    "cmi.objectives.n.score._children": "raw,min,max",
    "cmi.student_data._children": "mastery_score,max_time_allowed,time_limit_action",
    "cmi.student_preference._children": "audio,language,speed,text",
    "cmi.interactions._children":
        "id,objectives,time,type,correct_responses,weighting,student_response,"
        "result,latency",
    "cmi.interactions.n.objectives._children": "id",
    "cmi.interactions.n.correct_responses._children": "pattern",
}

# collection element -> {leaf: (permission, datatype)}
OBJECTIVE_FIELDS = {
    "id": (RW, CMIIdentifier),
    "score.raw": (RW, CMIBlankDecimal),
    "score.min": (RW, CMIBlankDecimal),
    "score.max": (RW, CMIBlankDecimal),
    "status": (RW, STATUS),
}

INTERACTION_FIELDS = {
    "id": (WO, CMIIdentifier),
    "time": (WO, CMITime),
    "type": (WO, INTERACTION_TYPE),
    "weighting": (WO, CMIDecimal),
    "student_response": (WO, CMIFeedback),
    "result": (WO, RESULT),
    "latency": (WO, CMITimespan),
}

ARRAY_RE = re.compile(r"^cmi\.(objectives|interactions)\.(\d+)\.(.+)$")
SUB_ARRAY_RE = re.compile(
    r"^cmi\.interactions\.(\d+)\.(objectives|correct_responses)\.(\d+)\.(\w+)$")
COUNT_RE = re.compile(r"^cmi\.(objectives|interactions)\._count$")


class CMIError(Exception):
    def __init__(self, code: str):
        super().__init__(ERROR_STRINGS.get(code, code))
        self.code = code


def parse_timespan(ts: str) -> float:
    """CMITimespan HHHH:MM:SS.SS -> seconds."""
    if not ts or not TIMESPAN.match(ts):
        return 0.0
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def format_timespan(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h:04d}:{m:02d}:{s:05.2f}"


class CMIModel:
    """One SCO's runtime data for one attempt."""

    def __init__(self, data: Optional[dict] = None):
        self.data = dict(data or {})
        self.initialized = False
        self.finished = False
        self.last_error = NO_ERROR
        self.dirty = set()

    # ---------------- helpers ----------------
    def _count(self, coll: str) -> int:
        prefix = f"cmi.{coll}."
        n = -1
        for k in self.data:
            m = re.match(rf"^cmi\.{coll}\.(\d+)\.", k)
            if m:
                n = max(n, int(m.group(1)))
        return n + 1

    def _lookup(self, key: str):
        """Return (permission, datatype) or raise CMIError."""
        if key in SCALARS:
            return SCALARS[key]

        if key in CHILDREN:
            return (RO, CMIAny)

        m = COUNT_RE.match(key)
        if m:
            return (RO, CMIInteger)

        m = SUB_ARRAY_RE.match(key)
        if m:
            _, coll, _, leaf = m.groups()
            if coll == "objectives" and leaf == "id":
                return (WO, CMIIdentifier)
            if coll == "correct_responses" and leaf == "pattern":
                return (WO, CMIFeedback)
            raise CMIError(NOT_IMPLEMENTED)

        m = ARRAY_RE.match(key)
        if m:
            coll, _idx, leaf = m.groups()
            if leaf.endswith("_children"):
                generic = f"cmi.{coll}.n.{leaf}"
                if generic in CHILDREN:
                    return (RO, CMIAny)
                raise CMIError(ELEMENT_CANNOT_HAVE_CHILDREN)
            if leaf.endswith("_count"):
                return (RO, CMIInteger)
            table = OBJECTIVE_FIELDS if coll == "objectives" else INTERACTION_FIELDS
            if leaf in table:
                return table[leaf]
            raise CMIError(NOT_IMPLEMENTED)

        # a known branch addressed as a leaf
        if key in ("cmi.core", "cmi.core.score", "cmi.objectives",
                   "cmi.interactions", "cmi.student_data",
                   "cmi.student_preference", "cmi"):
            raise CMIError(ELEMENT_CANNOT_HAVE_CHILDREN)

        raise CMIError(NOT_IMPLEMENTED)

    # ---------------- API surface ----------------
    def initialize(self) -> str:
        if self.initialized and not self.finished:
            self.last_error = GENERAL_EXCEPTION
            return "false"
        self.initialized = True
        self.finished = False
        self.last_error = NO_ERROR
        return "true"

    def get(self, key: str) -> str:
        if not self.initialized or self.finished:
            self.last_error = NOT_INITIALIZED
            return ""
        if not key:
            self.last_error = INVALID_ARGUMENT
            return ""

        try:
            perm, _dt = self._lookup(key)
        except CMIError as e:
            self.last_error = e.code
            return ""

        if perm == WO:
            self.last_error = ELEMENT_IS_WRITE_ONLY
            return ""

        self.last_error = NO_ERROR

        if key in CHILDREN:
            return CHILDREN[key]
        m = re.match(r"^cmi\.(objectives|interactions)\.\d+\.(.*_children)$", key)
        if m:
            return CHILDREN.get(f"cmi.{m.group(1)}.n.{m.group(2)}", "")
        m = COUNT_RE.match(key)
        if m:
            return str(self._count(m.group(1)))
        m = re.match(r"^cmi\.interactions\.(\d+)\.(objectives|correct_responses)\._count$", key)
        if m:
            idx, coll = m.group(1), m.group(2)
            n = -1
            for k in self.data:
                mm = re.match(rf"^cmi\.interactions\.{idx}\.{coll}\.(\d+)\.", k)
                if mm:
                    n = max(n, int(mm.group(1)))
            return str(n + 1)

        return self.data.get(key, "")

    def set(self, key: str, value: str) -> str:
        if not self.initialized or self.finished:
            self.last_error = NOT_INITIALIZED
            return "false"
        if not key:
            self.last_error = INVALID_ARGUMENT
            return "false"

        try:
            perm, dt = self._lookup(key)
        except CMIError as e:
            self.last_error = e.code
            return "false"

        if key in CHILDREN or key.endswith("_children"):
            self.last_error = ELEMENT_IS_KEYWORD
            return "false"
        if key.endswith("_count"):
            self.last_error = ELEMENT_IS_KEYWORD
            return "false"
        if perm == RO:
            self.last_error = ELEMENT_IS_READ_ONLY
            return "false"

        value = "" if value is None else str(value)
        if not dt.check(value):
            self.last_error = INCORRECT_DATA_TYPE
            return "false"

        self.data[key] = value
        self.dirty.add(key)
        self.last_error = NO_ERROR
        return "true"

    def finish(self) -> str:
        """Roll session_time into total_time, per the SCORM 1.2 run-time spec."""
        if not self.initialized:
            self.last_error = NOT_INITIALIZED
            return "false"
        session = self.data.get("cmi.core.session_time", "")
        if session:
            total = self.data.get("cmi.core.total_time", "0000:00:00.00")
            new_total = format_timespan(parse_timespan(total) + parse_timespan(session))
            self.data["cmi.core.total_time"] = new_total
            self.dirty.add("cmi.core.total_time")
        self.finished = True
        self.initialized = False
        self.last_error = NO_ERROR
        return "true"

    # ---------------- LMS-side seeding ----------------
    def seed(self, **values):
        """Write LMS-owned (read-only to the SCO) values without permission checks."""
        for k, v in values.items():
            key = k if k.startswith("cmi.") else "cmi." + k
            self.data[key] = str(v)
            self.dirty.add(key)

    def snapshot(self) -> dict:
        return dict(self.data)

    # ---------------- reporting ----------------
    @property
    def status(self) -> str:
        return self.data.get("cmi.core.lesson_status", "not attempted")

    @property
    def score(self) -> Optional[float]:
        raw = self.data.get("cmi.core.score.raw", "")
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None

    @property
    def total_seconds(self) -> float:
        return parse_timespan(self.data.get("cmi.core.total_time", ""))

    def interactions(self):
        out = []
        for i in range(self._count("interactions")):
            p = f"cmi.interactions.{i}."
            row = {k[len(p):]: v for k, v in self.data.items() if k.startswith(p)}
            if row:
                row["_index"] = i
                out.append(row)
        return out
