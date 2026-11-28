"""Check local SVG references and identifiable apparel callouts without editing the file."""

import argparse
from collections import Counter
from pathlib import Path
import re
from urllib.parse import unquote
from xml.etree import ElementTree as ET


SVG_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
NUMBER = re.compile(SVG_NUMBER)
SEPARATORS = re.compile(r"[\s,]*")
LOCAL_URL = re.compile(r"""url\(\s*(['"]?)#([^\s'")]+)\1\s*\)""", re.IGNORECASE)
ARG_COUNTS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}
SIMPLE_CLASS_RULE = re.compile(r"(?:^|(?<=[{}]))\s*\.([A-Za-z_][\w-]*)\s*\{[^{}]*\}")
LEADER_ROLES = {"leader", "dimension-line"}


def local_name(name):
    return name.rsplit("}", 1)[-1]


def path_anchors(path):
    """Count endpoints, including implicit repeated segments, on a single open path."""
    index = 0
    command = None
    count = 0
    while (index := SEPARATORS.match(path, index).end()) < len(path):
        if path[index].isalpha():
            command = path[index].upper()
            index += 1
            if count == 0 and command != "M":
                raise ValueError("must begin with M or m")
            if count and command == "M":
                raise ValueError("contains multiple subpaths")
            if command not in ARG_COUNTS:
                raise ValueError(f"expected an open path, found command {command}")
        if command is None:
            raise ValueError("must begin with M or m")
        for parameter in range(ARG_COUNTS[command]):
            index = SEPARATORS.match(path, index).end()
            if command == "A" and parameter in (3, 4):
                if path[index:index + 1] not in ("0", "1"):
                    raise ValueError("expected an arc flag")
                index += 1
            else:
                number = NUMBER.match(path, index)
                if number is None:
                    raise ValueError(f"missing or invalid parameters for {command}")
                index = number.end()
        count += 1
        if command == "M":
            command = "L"
    return count


def anchor_count(element):
    tag = local_name(element.tag)
    if tag == "line":
        return 2
    if tag == "path":
        return path_anchors(element.get("d", ""))
    if tag == "polyline":
        points = element.get("points", "")
        coordinates = NUMBER.findall(points)
        if SEPARATORS.fullmatch(NUMBER.sub("", points)) is None or len(coordinates) % 2:
            raise ValueError("invalid polyline point pairs")
        return len(coordinates) // 2
    raise ValueError(f"expected path, line or polyline, found {tag}")


def local_refs(element):
    for attribute, value in element.attrib.items():
        value = value.strip()
        if local_name(attribute) == "href" and value.startswith("#"):
            yield unquote(value[1:])
        yield from (unquote(match.group(2)) for match in LOCAL_URL.finditer(value))

def style_refs(element, classes):
    css = re.sub(r"/\*.*?\*/", "", element.text or "", flags=re.DOTALL)
    css = SIMPLE_CLASS_RULE.sub(lambda match: match.group() if match.group(1) in classes else "", css)
    yield from (unquote(match.group(2)) for match in LOCAL_URL.finditer(css))


def inspect_svg(root, prefixes, require_leaders=False, vector_only=False):
    ids = Counter(element.get("id") for element in root.iter() if element.get("id"))
    classes = {name for element in root.iter() for name in element.get("class", "").split()}
    issues = [f"duplicate ID {name!r} ({count} elements)" for name, count in ids.items() if count > 1]
    counts = Counter()
    matched = 0
    for element in root.iter():
        tag = local_name(element.tag)
        identifier = element.get("id", "")
        label = f"<{tag}>" + (f" #{identifier}" if identifier else "")
        references = style_refs(element, classes) if tag == "style" else local_refs(element)
        for target in dict.fromkeys(references):
            if target not in ids:
                issues.append(f"{label}: missing local reference #{target}")
        if vector_only and tag == "image":
            issues.append(f"{label}: image element in vector-only delivery")
        if element.get("data-role") in LEADER_ROLES or identifier.startswith(prefixes):
            matched += 1
            try:
                anchors = anchor_count(element)
            except ValueError as error:
                issues.append(f"{label}: unable to count leader anchors ({error})")
                continue
            counts[anchors] += 1
            if not 2 <= anchors <= 3:
                issues.append(f"{label}: {anchors} leader anchors, expected 2 to 3")
    if require_leaders and not matched:
        issues.append("no leaders identified; check data-role or --leader-prefix")
    return matched, counts, issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--leader-prefix", action="append", default=[], help="recognize an additional ID prefix")
    parser.add_argument("--require-leaders", action="store_true", help="fail when no leader is identified")
    parser.add_argument("--vector-only", action="store_true", help="report SVG image elements")
    args = parser.parse_args()
    if any(not prefix for prefix in args.leader_prefix):
        parser.error("--leader-prefix requires a non-empty prefix")
    prefixes = ("\u6807\u6ce8\u7ebf", *args.leader_prefix)
    status = 0
    for path in args.files:
        try:
            root = ET.parse(path).getroot()
            if local_name(root.tag) != "svg":
                raise ValueError("root element is not svg")
        except (OSError, ET.ParseError, ValueError) as error:
            print(f"{path}: unreadable SVG ({error})")
            status = 2
            continue
        matched, counts, issues = inspect_svg(root, prefixes, args.require_leaders, args.vector_only)
        detail = ", ".join(f"{anchors} anchors: {count}" for anchors, count in sorted(counts.items()))
        if not matched:
            description = "leader anchors not checked (no recognized leaders)"
        else:
            description = f"{matched} leaders identified ({detail or 'none counted'})"
        print(f"{path}: {description}; {len(issues)} issue(s)")
        for issue in issues:
            print(f"  {issue}")
        if issues:
            status = max(status, 1)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
