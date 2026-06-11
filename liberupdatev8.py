import io
import os
import xml.etree.ElementTree as ET
from PIL import Image

ET.register_namespace("", "http://www.music-encoding.org/ns/mei")

MEI_NS = "http://www.music-encoding.org/ns/mei"
MEI_NS_BRACE = f"{{{MEI_NS}}}"

_XML_MODEL_PIS = "\n".join([
    '<?xml-model href="https://music-encoding.org/schema/5.0/mei-all.rng"'
    ' type="application/xml"'
    ' schematypens="http://relaxng.org/ns/structure/1.0"?>',
    '<?xml-model href="https://music-encoding.org/schema/5.0/mei-all.rng"'
    ' type="application/xml"'
    ' schematypens="http://purl.oclc.org/dsdl/schematron"?>',
])


def _get_image_dims(index, iiif_dir):
    """Return (width, height) for the page image, or None if not found."""
    if iiif_dir is None:
        return None
    for suffix in ("", "_unscaled", "_scaled"):
        path = os.path.join(iiif_dir, f"liber_{index}{suffix}.jpg")
        if os.path.exists(path):
            with Image.open(path) as img:
                return img.size  # (width, height)
    return None


def main(filename, out_dir, iiif_dir=None):
    tree = ET.parse(filename)
    root = tree.getroot()

    div_dict = {
        "minor": "maior", "minior": "maior", "major": "maxima",
        "final": "finalis", "small": "minima", "comma": "virgula",
    }
    epi_dict = {"horizontal": "h", "vertical": "v"}

    epis = b""
    has_episema = False
    flag = False
    neume_flag = False
    extra_nc = {}
    extra_neume = {}

    index = os.path.splitext(os.path.basename(filename))[0][:4]
    dims = _get_image_dims(index, iiif_dir)

    # Collect surface xml:id (one per file) for pb@facs
    surface_id = None
    for el in root.iter(f"{MEI_NS_BRACE}surface"):
        for attr in el.attrib:
            if attr.endswith("}id") or attr == "xml:id":
                surface_id = el.attrib[attr]
                break
        if surface_id:
            break

    # Collect first clef's shape and line for staffDef
    clef_shape, clef_line = None, None
    for el in root.iter(f"{MEI_NS_BRACE}clef"):
        clef_shape = el.attrib.get("shape")
        clef_line = el.attrib.get("line")
        if clef_shape and clef_line:
            break

    root.attrib["meiversion"] = "5.0+Neumes"

    # Fix any division elements misplaced inside nc elements (data quality issue in some source files)
    parent_map = {c: p for p in root.iter() for c in p}
    for nc_el in list(root.iter(f"{MEI_NS_BRACE}nc")):
        misplaced = [c for c in nc_el if c.tag == f"{MEI_NS_BRACE}division"]
        if misplaced:
            neume_el = parent_map.get(nc_el)
            if neume_el is not None and neume_el.tag.endswith("neume"):
                layer_el = parent_map.get(neume_el)
                if layer_el is not None:
                    insert_idx = list(layer_el).index(neume_el) + 1
                    for i, div in enumerate(misplaced):
                        nc_el.remove(div)
                        layer_el.insert(insert_idx + i, div)

    # Remove empty container elements that the schema requires to be non-empty;
    # if a parent container becomes empty as a result, remove it too
    parent_map = {c: p for p in root.iter() for c in p}
    for tag_suffix, parent_suffix in [("lg", "div"), ("staffGrp", "scoreDef")]:
        for el in list(root.iter(f"{MEI_NS_BRACE}{tag_suffix}")):
            if len(el) == 0:
                parent = parent_map.get(el)
                if parent is not None:
                    parent.remove(el)
                    if len(parent) == 0 and parent.tag.endswith(parent_suffix):
                        grandparent = parent_map.get(parent)
                        if grandparent is not None:
                            grandparent.remove(parent)

    for child in root.iter("*"):

        if child.tag.endswith("facsimile"):
            child.attrib["type"] = "transcription"

        if child.tag.endswith("staffDef"):
            child.attrib["notationtype"] = "neume"
            child.attrib["lines"] = "4"
            if clef_shape:
                child.attrib["clef.shape"] = clef_shape
            if clef_line:
                child.attrib["clef.line"] = clef_line

        if child.tag.endswith("surface"):
            if dims:
                child.attrib["lrx"] = str(dims[0])
                child.attrib["lry"] = str(dims[1])

        if child.tag.endswith("graphic"):
            for att in list(child.attrib):
                if att.endswith("href"):
                    child.attrib["target"] = child.attrib.pop(att)

        if child.tag.endswith("pb"):
            for att in list(child.attrib):
                if att.endswith("pageref"):
                    pageref = child.attrib.pop(att)
                    break
            for child_2 in root.iter():
                for attr, value in child_2.attrib.items():
                    if attr.endswith("id") and value == pageref:
                        child.attrib["n"] = child_2.attrib["n"]
                        break
            if surface_id:
                child.attrib["facs"] = surface_id

        if child.tag.endswith("sb"):
            for att in list(child.attrib):
                if att.endswith("systemref"):
                    systemref = child.attrib.pop(att)
                    break
            for child_2 in root.iter():
                for attr, value in child_2.attrib.items():
                    if attr.endswith("id") and value == systemref:
                        child.attrib["facs"] = child_2.attrib["facs"]
                        break

        if child.tag.endswith("zone"):
            for attr in list(child.attrib):
                if attr.endswith("ulx") and int(child.attrib[attr]) < 0:
                    child.attrib["label"] = f"ulx = {child.attrib[attr]} "
                    child.attrib[attr] = "0"
                    break
            for attr in list(child.attrib):
                if attr.endswith("lrx") and int(child.attrib[attr]) < 0:
                    existing = child.attrib.get("label", "")
                    child.attrib["label"] = existing + f"lrx = {child.attrib[attr]} "
                    child.attrib[attr] = "0"
                    break

        if child.tag.endswith("dot"):
            child.tag = "signifLet"
            for att in list(child.attrib):
                if att.endswith("form"):
                    del child.attrib[att]
                    break

        #neumes become syllables, ncs become neumes, and notes become ncs. Relevant info from each goes into the other

        if child.tag.endswith("neume"):
            extra_neume = dict(child.attrib)
            child.attrib.clear()
            neume_flag = True
            for att in list(extra_neume):
                if att.endswith("name"):
                    extra_neume["type"] = extra_neume.pop(att)
                    break
            for att in list(extra_neume):
                if att.endswith("id"):
                    child.attrib["xml:id"] = extra_neume.pop(att)
                    break
            for att in list(extra_neume):
                if att == "variant" or att.endswith("}variant"):
                    extra_neume["type"] = extra_neume.get("type", "") + extra_neume.pop(att)
                    break

        if child.tag.endswith("nc"):
            extra_nc = dict(child.attrib)
            child.attrib.clear()
            if neume_flag:
                neume_flag = False
                child.attrib.update(extra_neume)
            for att in list(extra_nc):
                if att.endswith("id"):
                    child.attrib["xml:id"] = extra_nc.pop(att)
                    break
            flag = True

        if child.tag.endswith("division"):
            for att in list(child.attrib):
                if att.endswith("form"):
                    child.attrib[att] = div_dict[child.attrib[att]]
                    break

        if child.tag.endswith("note"):
            if flag:
                flag = False
                child.attrib.update(extra_nc)
            for att in list(child.attrib):
                if att.endswith("inclinatum"):
                    child.attrib["tilt"] = "se"
                    del child.attrib[att]
                    break
            for modifier in ("quilisma", "liquescent", "oriscus", "strophicus"):
                for att in list(child.attrib):
                    if att == modifier or att.endswith("}" + modifier):
                        del child.attrib[att]
                        child.append(ET.Element(f"{{{MEI_NS}}}{modifier}"))
                        break
            if has_episema:
                has_episema = False
                child.append(ET.fromstring(epis))

        #accids don't have octs or pnames in MEI 5.0

        if child.tag.endswith("accid"):
            for att in list(child.attrib):
                if att.endswith("oct"):
                    del child.attrib[att]
                    break
            for att in list(child.attrib):
                if att.endswith("pname"):
                    del child.attrib[att]
                    break

        if child.tag.endswith("episema"): #episemas need to get moved to the first nc inside a neume
            child.tag = "apisema"
            has_episema = True
            for att in list(child.attrib):
                if att.endswith("form"):
                    child.attrib[att] = epi_dict.get(child.attrib[att], child.attrib[att])
                    break
            for att in list(child.attrib):
                if att.endswith("startid") or att.endswith("endid"):
                    del child.attrib[att]
            epis = ET.tostring(child)
            child.tag = "TODELETE"

    new_root = ET.Element(root.tag, root.attrib)
    stack = [(new_root, root)]

    while stack:
        new_element, old_element = stack.pop()
        for child in old_element:
            tag = child.tag

            if tag.endswith("layout") or tag.endswith("TODELETE"):
                continue

            if tag.endswith("neume"):
                tag = f"{MEI_NS_BRACE}syllable"
            elif tag.endswith("nc"):
                tag = f"{MEI_NS_BRACE}neume"
            elif tag.endswith("note"):
                tag = f"{MEI_NS_BRACE}nc"
            if tag.endswith("apisema"):
                tag = f"{MEI_NS_BRACE}episema"
            if tag.endswith("division"):
                tag = f"{MEI_NS_BRACE}divLine"
            if tag == "signifLet":
                tag = f"{MEI_NS_BRACE}signifLet"

            attribs = dict(child.attrib)
            if "facs" in attribs:
                attribs["facs"] = " ".join(
                    r if r.startswith("#") else "#" + r
                    for r in attribs["facs"].split()
                )

            new_child = ET.Element(tag, attribs)
            new_child.text = child.text
            new_child.tail = child.tail
            if tag == f"{MEI_NS_BRACE}syllable":
                new_child.append(ET.Element(f"{MEI_NS_BRACE}syl"))
            new_element.append(new_child)
            stack.append((new_child, child))

    os.makedirs(out_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(filename))[0]
    out_path = os.path.join(out_dir, base + " - mei5.mei")
    new_tree = ET.ElementTree(new_root)

    buf = io.StringIO()
    new_tree.write(buf, encoding="unicode", xml_declaration=True)
    xml_content = buf.getvalue()
    first_nl = xml_content.index("\n")
    xml_content = xml_content[:first_nl + 1] + _XML_MODEL_PIS + "\n" + xml_content[first_nl + 1:]

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(xml_content)
