"""Parse imsmanifest.xml into an activity tree.

Handles SCORM 1.2 fully and tolerates SCORM 2004 manifests well enough to list
and launch their SCOs (the 2004 sequencing model is not implemented).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import unquote

CP11 = "http://www.imsproject.org/xsd/imscp_rootv1p1p2"
CP13 = "http://www.imsglobal.org/xsd/imscp_v1p1"
ADL12 = "http://www.adlnet.org/xsd/adlcp_rootv1p2"
ADL13 = "http://www.adlnet.org/xsd/adlcp_v1p3"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find_attr(el: ET.Element, name: str) -> str:
    """Attribute lookup ignoring namespace prefix."""
    for k, v in el.attrib.items():
        if _local(k) == name:
            return v
    return ""


def _children(el: ET.Element, name: str):
    return [c for c in el if _local(c.tag) == name]


def _child(el: ET.Element, name: str) -> Optional[ET.Element]:
    c = _children(el, name)
    return c[0] if c else None


def _text(el: Optional[ET.Element]) -> str:
    return (el.text or "").strip() if el is not None else ""


@dataclass
class Resource:
    identifier: str
    type: str = "webcontent"
    scormtype: str = ""
    href: str = ""
    base: str = ""
    files: list = field(default_factory=list)
    dependencies: list = field(default_factory=list)


@dataclass
class Item:
    identifier: str
    title: str = ""
    identifierref: str = ""
    visible: bool = True
    parameters: str = ""
    mastery_score: Optional[float] = None
    max_time_allowed: str = ""
    time_limit_action: str = ""
    datafromlms: str = ""
    prerequisites: str = ""
    children: list = field(default_factory=list)
    # resolved at parse time
    href: str = ""
    is_sco: bool = False
    depth: int = 0

    @property
    def launchable(self) -> bool:
        return bool(self.href)


@dataclass
class Organization:
    identifier: str
    title: str = ""
    items: list = field(default_factory=list)


@dataclass
class Manifest:
    identifier: str
    version: str = ""
    schema: str = ""
    schemaversion: str = ""
    base: str = ""
    organizations: list = field(default_factory=list)
    default_org: str = ""
    resources: dict = field(default_factory=dict)

    @property
    def organization(self) -> Optional[Organization]:
        for o in self.organizations:
            if o.identifier == self.default_org:
                return o
        return self.organizations[0] if self.organizations else None

    @property
    def scorm_version(self) -> str:
        sv = (self.schemaversion or "").strip()
        if sv.startswith("1.2"):
            return "1.2"
        if "2004" in sv or sv.startswith("CAM 1.3") or sv.startswith("1.3"):
            return "2004"
        return sv or "unknown"

    def flatten(self):
        """Depth-first list of every item in the default organization."""
        out = []

        def walk(items, depth):
            for it in items:
                it.depth = depth
                out.append(it)
                walk(it.children, depth + 1)

        org = self.organization
        if org:
            walk(org.items, 0)
        return out

    def launchable_items(self):
        return [i for i in self.flatten() if i.launchable]


class ManifestError(Exception):
    pass


def _join(base: str, href: str) -> str:
    if not href:
        return ""
    if href.startswith(("http://", "https://", "/")):
        return href
    b = (base or "").strip()
    if b and not b.endswith("/"):
        b += "/"
    return (b + href).lstrip("/")


def parse(xml_bytes: bytes) -> Manifest:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise ManifestError(f"imsmanifest.xml is not well-formed XML: {e}") from e

    if _local(root.tag) != "manifest":
        raise ManifestError(f"root element is <{_local(root.tag)}>, expected <manifest>")

    man = Manifest(
        identifier=_find_attr(root, "identifier") or "MANIFEST",
        version=_find_attr(root, "version"),
        base=_find_attr(root, "base"),
    )

    meta = _child(root, "metadata")
    if meta is not None:
        man.schema = _text(_child(meta, "schema"))
        man.schemaversion = _text(_child(meta, "schemaversion"))

    # ---- resources ----
    res_root = _child(root, "resources")
    if res_root is not None:
        res_base = _find_attr(res_root, "base")
        for r in _children(res_root, "resource"):
            rid = _find_attr(r, "identifier")
            if not rid:
                continue
            rbase = _join(res_base, _find_attr(r, "base"))
            res = Resource(
                identifier=rid,
                type=_find_attr(r, "type") or "webcontent",
                scormtype=_find_attr(r, "scormType") or _find_attr(r, "scormtype"),
                href=_find_attr(r, "href"),
                base=rbase,
                files=[_find_attr(f, "href") for f in _children(r, "file")],
                dependencies=[_find_attr(d, "identifierref")
                              for d in _children(r, "dependency")],
            )
            man.resources[rid] = res

    # ---- organizations ----
    orgs_root = _child(root, "organizations")
    if orgs_root is None:
        raise ManifestError("<organizations> element is missing")
    man.default_org = _find_attr(orgs_root, "default")

    def parse_item(el: ET.Element) -> Item:
        it = Item(
            identifier=_find_attr(el, "identifier"),
            title=_text(_child(el, "title")),
            identifierref=_find_attr(el, "identifierref"),
            visible=_find_attr(el, "isvisible").lower() != "false",
            parameters=_find_attr(el, "parameters"),
        )
        # NB: an ElementTree Element with no children is falsy, so `a or b`
        # silently discards a valid leaf element. Test against None explicitly.
        ms = _child(el, "masteryscore")
        if ms is None:
            ms = _child(el, "minNormalizedMeasure")
        if ms is not None and _text(ms):
            try:
                v = float(_text(ms))
                # 2004 uses a 0..1 normalized measure
                it.mastery_score = v * 100 if 0 <= v <= 1 and "." in _text(ms) and v <= 1 else v
            except ValueError:
                pass
        it.max_time_allowed = _text(_child(el, "maxtimeallowed"))
        it.time_limit_action = _text(_child(el, "timelimitaction"))
        it.datafromlms = _text(_child(el, "datafromlms"))
        pre = _child(el, "prerequisites")
        it.prerequisites = _text(pre)
        for sub in _children(el, "item"):
            it.children.append(parse_item(sub))
        return it

    for o in _children(orgs_root, "organization"):
        org = Organization(
            identifier=_find_attr(o, "identifier"),
            title=_text(_child(o, "title")) or "Course",
        )
        for el in _children(o, "item"):
            org.items.append(parse_item(el))
        man.organizations.append(org)

    if not man.organizations:
        raise ManifestError("manifest declares no <organization>")
    if not man.default_org:
        man.default_org = man.organizations[0].identifier

    # ---- resolve item launch targets ----
    for it in man.flatten():
        if not it.identifierref:
            continue
        res = man.resources.get(it.identifierref)
        if res is None:
            continue
        href = _join(res.base, res.href)
        href = _join(man.base, href)
        if href:
            it.href = unquote(href)
            it.is_sco = res.scormtype.lower() == "sco"
        if it.mastery_score is None and it.is_sco:
            pass

    return man


def describe(man: Manifest) -> str:
    org = man.organization
    lines = [
        f"identifier   : {man.identifier}",
        f"schema       : {man.schema} {man.schemaversion} (detected {man.scorm_version})",
        f"organization : {org.title if org else '-'}",
        f"resources    : {len(man.resources)}",
        f"items        : {len(man.flatten())} ({len(man.launchable_items())} launchable)",
    ]
    return "\n".join(lines)
