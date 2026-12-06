"""Small helpers for 7th Heaven's .NET XmlSerializer files.

Every file has the same shape: an XML declaration, a root with the xsi/xsd namespace attributes,
and indented elements. Parsing keeps unknown elements and their order; writing only touches the
tree it is given.
"""

import os
import xml.etree.ElementTree as ET

XSI = "http://www.w3.org/2001/XMLSchema-instance"
XSD = "http://www.w3.org/2001/XMLSchema"
DECLARATION = '<?xml version="1.0" encoding="utf-8"?>\n'


class XmlError(Exception):
    pass


def parse(path):
    """Read a file, accepting the UTF-8 BOM .NET writes."""
    try:
        return ET.parse(os.fspath(path))
    except ET.ParseError as e:
        raise XmlError("%s: %s" % (path, e)) from e


def parse_bytes(data):
    try:
        return ET.ElementTree(ET.fromstring(data))
    except ET.ParseError as e:
        raise XmlError(str(e)) from e


def root(tag):
    return ET.Element(tag, {"xmlns:xsi": XSI, "xmlns:xsd": XSD})


def text(parent, tag, default=""):
    node = parent.find(tag) if parent is not None else None
    if node is None or node.text is None:
        return default
    return node.text.strip()


def child(parent, tag, create=False):
    node = parent.find(tag)
    if node is None and create:
        node = ET.SubElement(parent, tag)
    return node


def set_text(parent, tag, value, before=None):
    """Set TAG's text, keeping its place; a missing tag goes before BEFORE or at the end."""
    node = parent.find(tag)
    if node is None:
        node = ET.Element(tag)
        if before is not None:
            children = list(parent)
            if before in children:
                node.tail = children[children.index(before)].tail
                children[children.index(before)].tail = None
                parent.insert(children.index(before), node)
                return node
        parent.append(node)
    node.text = "" if value is None else str(value)
    return node


def remove(parent, tag):
    for node in parent.findall(tag):
        parent.remove(node)


def strings(parent, wrapper, tag="string"):
    """The values in a list wrapper (`<Tags><string>...`), or direct children when no wrapper."""
    node = parent.find(wrapper) if wrapper else parent
    if node is None:
        return []
    return [(entry.text or "").strip() for entry in node.findall(tag)]


def indent(tree):
    ET.indent(tree, space="  ")


def write(tree, path):
    """Write the tree the way .NET writes: declaration, two-space indentation, LF."""
    indent(tree)
    data = ET.tostring(tree.getroot(), encoding="unicode")
    with open(os.fspath(path), "w", encoding="utf-8", newline="\n") as f:
        f.write(DECLARATION)
        f.write(data)
        f.write("\n")
