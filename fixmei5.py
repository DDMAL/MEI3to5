#!/usr/bin/env python3
"""
fixmei5.py — Convert MEI5 files from the Liber Usualis conversion pipeline
to the CDN/NEON-compatible format.

Key structural differences fixed (using CDN encoding script as truth):
  - Merge all <staff><layer> elements into ONE <staff n="1"><layer n="1">
  - Move <pb> from <section> level into the merged layer (as first child)
  - Reduce <staffDef> to a single entry with notationtype/lines/clef attrs
  - All elements (syllable, neume, nc, divLine, etc.) → MEI namespace
  - facs values → prepend # where missing
  - <facsimile> → type="transcription"
  - <surface> → lrx/lry from IIIF image; remove <graphic> child
  - <neume> → strip type and facs attrs
  - <nc> → facs moved from parent neume (first nc gets it)
  - <mdiv> → remove type attr
  - <div>/<lg>/<l> inside <section> → removed
  - meiversion="5.1" on root
  - <?xml-model?> PIs inserted before root element

Usage:
  python fixmei5.py INPUT.mei [OUTPUT.mei] [--iiif IIIF_DIR]
  python fixmei5.py --batch "Liber Usualis - mei5/0781 - 1560" \\
      --count 2 --out-dir test_output --iiif IIIF
  python fixmei5.py --batch DIR --in-place          # overwrite originals
"""

import argparse
import io
import re
import sys
from pathlib import Path
import xml.etree.ElementTree as ET

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MEI_NS = "http://www.music-encoding.org/ns/mei"
XML_NS = "http://www.w3.org/XML/1998/namespace"
MEI_Q  = f"{{{MEI_NS}}}"
XML_Q  = f"{{{XML_NS}}}"

XML_MODEL_PIS = (
    '<?xml-model href="https://music-encoding.org/schema/5.1/mei-all.rng"'
    ' type="application/xml"'
    ' schematypens="http://relaxng.org/ns/structure/1.0"?>\n'
    '<?xml-model href="https://music-encoding.org/schema/5.1/mei-all.rng"'
    ' type="application/xml"'
    ' schematypens="http://purl.oclc.org/dsdl/schematron"?>'
)

# Elements the old Liber conversion script emitted without any namespace
NO_NS_TAGS = frozenset([
    'syllable', 'neume', 'nc', 'divLine',
    'episema', 'signifLeft', 'signifLet', 'syl', 'liquescent', 'custos',
])

# Attributes that are MEI3 link attributes and must be stripped from episema in MEI5
# (episema lives inside nc in MEI5 — startid/endid are redundant and schema-invalid)
EPISEMA_STRIP_ATTRS = frozenset(['startid', 'endid'])

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def local(tag: str) -> str:
    return tag.split('}')[-1] if '}' in tag else tag

def mei(name: str) -> str:
    return f"{MEI_Q}{name}"

def xml_id(elem) -> str:
    return elem.get(f"{XML_Q}id", "")

def ensure_hash(val: str) -> str:
    if val and not val.startswith('#'):
        return '#' + val
    return val

# ---------------------------------------------------------------------------
# IIIF image dimensions
# ---------------------------------------------------------------------------

def get_image_dims(iiif_root: Path, file_number: int):
    """Return (width, height) of the IIIF image for file_number, else (None, None)."""
    if not iiif_root or not file_number:
        return None, None
    try:
        from PIL import Image
    except ImportError:
        return None, None
    candidates = [
        f"liber_{file_number:04d}.jpg",
        f"liber_{file_number:04d}_scaled.jpg",
    ]
    for subdir in sorted(iiif_root.iterdir()):
        if not subdir.is_dir():
            continue
        for name in candidates:
            p = subdir / name
            if p.exists():
                with Image.open(p) as img:
                    return img.size  # (width, height)
    return None, None

# ---------------------------------------------------------------------------
# Context collection (single read-only pass)
# ---------------------------------------------------------------------------

def collect_context(root, iiif_root, file_number: int) -> dict:
    ctx = {
        'surface_id':  None,
        'clef_shape':  'C',
        'clef_line':   '3',
        'img_width':   None,
        'img_height':  None,
        'neume_facs':  {},   # xml:id → '#zone-id'
    }
    found_clef = False
    for elem in root.iter():
        ln = local(elem.tag)
        if ln == 'surface' and ctx['surface_id'] is None:
            ctx['surface_id'] = xml_id(elem)
        elif ln == 'clef' and not found_clef:
            ctx['clef_shape'] = elem.get('shape', 'C')
            ctx['clef_line']  = elem.get('line',  '3')
            found_clef = True
        elif ln == 'neume':
            facs = elem.get('facs', '')
            if facs:
                ctx['neume_facs'][xml_id(elem)] = ensure_hash(facs)

    if iiif_root:
        w, h = get_image_dims(iiif_root, file_number)
        ctx['img_width']  = w
        ctx['img_height'] = h
    return ctx

# ---------------------------------------------------------------------------
# Low-level element copying with attribute fixes (no structural changes)
# ---------------------------------------------------------------------------

def copy_elem_fixed(elem, ctx: dict, nc_facs: str = None) -> ET.Element:
    """
    Return a deep copy of elem with all attribute-level fixes applied.
    Does NOT recurse into children — caller handles that.
    """
    ln = local(elem.tag)

    # signifLeft was a typo in the conversion script; the schema element is signifLet
    if ln == 'signifLeft':
        ln = 'signifLet'

    new_tag = mei(ln) if ln in NO_NS_TAGS else elem.tag
    if ln == 'signifLet':
        new_tag = mei('signifLet')

    attrib = {}
    for k, v in elem.attrib.items():
        if k == 'facs':
            v = ensure_hash(v)
        attrib[k] = v

    # Per-element attribute mutations
    if ln == 'mei':
        attrib['meiversion'] = '5.1'
    elif ln == 'facsimile':
        attrib['type'] = 'transcription'
    elif ln == 'surface':
        if ctx.get('img_width') is not None:
            attrib['lrx'] = str(ctx['img_width'])
            attrib['lry'] = str(ctx['img_height'])
    elif ln == 'pb':
        attrib.pop('n', None)
        if ctx.get('surface_id'):
            attrib['facs'] = '#' + ctx['surface_id']
    elif ln == 'staffDef':
        attrib['notationtype'] = 'neume'
        attrib['lines'] = '4'
        attrib['clef.shape'] = ctx['clef_shape']
        attrib['clef.line']  = ctx['clef_line']
    elif ln == 'mdiv':
        attrib.pop('type', None)
    elif ln == 'episema':
        # Strip MEI3 link attributes — episema is inside nc in MEI5, no startid/endid needed
        for bad in EPISEMA_STRIP_ATTRS:
            attrib.pop(bad, None)
    elif ln == 'neume':
        attrib.pop('type', None)
        attrib.pop('facs', None)
    elif ln == 'nc' and nc_facs:
        attrib['facs'] = nc_facs

    new_elem = ET.Element(new_tag, attrib)
    new_elem.text = elem.text
    new_elem.tail = elem.tail
    return new_elem

# ---------------------------------------------------------------------------
# Deep copy with attribute fixes (for non-structural subtrees)
# ---------------------------------------------------------------------------

def deep_copy_fixed(elem, ctx: dict, parent_ln: str = None, nc_facs: str = None):
    """
    Recursively copy elem with all fixes, returning new Element (or None to delete).
    For most of the tree this is straightforward; the neume→nc facs migration
    is handled here.
    """
    ln = local(elem.tag)

    # Deletions
    if ln == 'graphic' and parent_ln == 'surface':
        return None
    if ln in ('div', 'lg', 'l') and parent_ln == 'section':
        return None

    new_elem = copy_elem_fixed(elem, ctx, nc_facs=nc_facs)

    if ln == 'neume':
        # Pass facs to first nc child only
        this_nc_facs = ctx['neume_facs'].get(xml_id(elem))
        first_nc_done = False
        for child in elem:
            cln = local(child.tag)
            child_nc_facs = None
            if cln == 'nc' and not first_nc_done:
                child_nc_facs = this_nc_facs
                first_nc_done = True
            new_child = deep_copy_fixed(child, ctx, parent_ln=ln, nc_facs=child_nc_facs)
            if new_child is not None:
                new_elem.append(new_child)
    else:
        for child in elem:
            new_child = deep_copy_fixed(child, ctx, parent_ln=ln)
            if new_child is not None:
                new_elem.append(new_child)

    return new_elem

# ---------------------------------------------------------------------------
# Extract the flat sequence of music elements from all layers
# ---------------------------------------------------------------------------

def extract_layer_contents(section_elem):
    """
    Walk the section's staff/layer children (in order) and return
    (pb_elem_or_None, [all layer child elements in order]).

    The old format has:
        <section>
          <pb n="781"/>         ← section-level pb (collect it)
          <staff n="1">
            <layer n="1">
              <sb .../>
              <syllable .../> ...
            </layer>
          </staff>
          <staff n="2">
            <layer n="1">
              <sb .../>
              ...
            </layer>
          </staff>
          <div>...</div>       ← ignored
        </section>
    """
    pb_elem     = None
    all_children = []    # in document order

    for child in section_elem:
        ln = local(child.tag)

        if ln == 'pb':
            pb_elem = child
            continue

        if ln in ('div', 'lg', 'l'):
            continue   # skip text blocks

        if ln == 'staff':
            for layer in child:
                lln = local(layer.tag)
                if lln == 'layer':
                    all_children.extend(list(layer))
            continue

        # Anything else at section level (shouldn't happen, but keep it)
        all_children.append(child)

    return pb_elem, all_children

# ---------------------------------------------------------------------------
# Rebuild the section in CDN format
# ---------------------------------------------------------------------------

def build_section(src_section, ctx: dict) -> ET.Element:
    """
    Given the original <section>, return a new <section> in CDN format:
        <section>
          <staff n="1">
            <layer n="1">
              <pb facs="#surface-id"/>
              <sb .../>
              [all elements from all staves, in order]
            </layer>
          </staff>
        </section>
    """
    pb_src, layer_kids = extract_layer_contents(src_section)

    # Build new section
    sec_attrib = {}
    for k, v in src_section.attrib.items():
        sec_attrib[k] = v
    new_section = ET.Element(mei('section'), sec_attrib)
    new_section.text = '\n'

    new_staff = ET.SubElement(new_section, mei('staff'))
    new_staff.set('n', '1')

    new_layer = ET.SubElement(new_staff, mei('layer'))
    new_layer.set('n', '1')

    # First child: pb (fixed)
    if pb_src is not None:
        new_pb = copy_elem_fixed(pb_src, ctx)
        new_layer.append(new_pb)

    # Then all layer children from every staff, in order, with fixes applied
    for kid in layer_kids:
        ln = local(kid.tag)
        if ln in ('div', 'lg', 'l'):
            continue
        new_kid = deep_copy_fixed(kid, ctx, parent_ln='layer')
        if new_kid is not None:
            new_layer.append(new_kid)

    return new_section

# ---------------------------------------------------------------------------
# Rebuild staffGrp with a single staffDef
# ---------------------------------------------------------------------------

def build_staffgrp(src_staffgrp, ctx: dict) -> ET.Element:
    """
    Return a new <staffGrp> with exactly ONE <staffDef n="1"> carrying
    notationtype, lines, clef.shape, clef.line.
    """
    # Carry over staffGrp xml:id if present
    sg_attrib = {}
    for k, v in src_staffgrp.attrib.items():
        sg_attrib[k] = v

    new_sg = ET.Element(mei('staffGrp'), sg_attrib)

    # Take the first staffDef as template (for xml:id) but force n="1"
    first_sd = None
    for child in src_staffgrp:
        if local(child.tag) == 'staffDef':
            first_sd = child
            break

    sd_attrib = {}
    if first_sd is not None:
        for k, v in first_sd.attrib.items():
            sd_attrib[k] = v
    sd_attrib['n'] = '1'
    sd_attrib['notationtype'] = 'neume'
    sd_attrib['lines'] = '4'
    sd_attrib['clef.shape'] = ctx['clef_shape']
    sd_attrib['clef.line']  = ctx['clef_line']

    new_sd = ET.SubElement(new_sg, mei('staffDef'))
    for k, v in sd_attrib.items():
        new_sd.set(k, v)

    return new_sg

# ---------------------------------------------------------------------------
# Full tree rewrite
# ---------------------------------------------------------------------------

def rewrite_tree(root, ctx: dict) -> ET.Element:
    """
    Rewrite the entire tree. Structural rewrites (section, staffGrp) are handled
    explicitly; everything else uses deep_copy_fixed.
    """
    new_root = copy_elem_fixed(root, ctx)

    for child in root:
        ln = local(child.tag)

        if ln == 'meiHead':
            new_root.append(deep_copy_fixed(child, ctx, parent_ln='mei'))

        elif ln == 'music':
            new_music = copy_elem_fixed(child, ctx)
            new_root.append(new_music)

            for music_child in child:
                mcln = local(music_child.tag)

                if mcln == 'facsimile':
                    new_facs = copy_elem_fixed(music_child, ctx)
                    new_music.append(new_facs)

                    for facs_child in music_child:
                        fcln = local(facs_child.tag)
                        if fcln == 'graphic':
                            continue   # remove graphic
                        new_facs.append(deep_copy_fixed(facs_child, ctx, parent_ln='facsimile'))

                elif mcln == 'body':
                    new_body = deep_copy_rewrite_body(music_child, ctx)
                    new_music.append(new_body)

                else:
                    new_music.append(deep_copy_fixed(music_child, ctx, parent_ln='music'))

        else:
            new_root.append(deep_copy_fixed(child, ctx, parent_ln='mei'))

    return new_root


def deep_copy_rewrite_body(body_elem, ctx: dict) -> ET.Element:
    """Walk body → mdiv → score, rewriting scoreDef/staffGrp and section specially."""
    new_body = copy_elem_fixed(body_elem, ctx)

    for mdiv in body_elem:
        new_mdiv = copy_elem_fixed(mdiv, ctx)   # strips type="solesmes"
        new_body.append(new_mdiv)

        for score in mdiv:
            new_score = copy_elem_fixed(score, ctx)
            new_mdiv.append(new_score)

            for score_child in score:
                scln = local(score_child.tag)

                if scln == 'scoreDef':
                    new_scoredef = copy_elem_fixed(score_child, ctx)
                    new_score.append(new_scoredef)

                    for sd_child in score_child:
                        sdln = local(sd_child.tag)
                        if sdln == 'staffGrp':
                            new_scoredef.append(build_staffgrp(sd_child, ctx))
                        else:
                            new_scoredef.append(deep_copy_fixed(sd_child, ctx, parent_ln='scoreDef'))

                elif scln == 'section':
                    new_score.append(build_section(score_child, ctx))

                else:
                    new_score.append(deep_copy_fixed(score_child, ctx, parent_ln='score'))

    return new_body

# ---------------------------------------------------------------------------
# File-level entry point
# ---------------------------------------------------------------------------

def fix_file(input_path: Path, output_path: Path, iiif_root: Path = None) -> bool:
    ET.register_namespace("", MEI_NS)
    ET.register_namespace("xml", XML_NS)

    try:
        tree = ET.parse(str(input_path))
    except ET.ParseError as exc:
        print(f"  ✗ Parse error in {input_path.name}: {exc}", file=sys.stderr)
        return False

    root = tree.getroot()

    m = re.match(r'^(\d+)', input_path.stem)
    file_number = int(m.group(1)) if m else None

    ctx = collect_context(root, iiif_root, file_number)
    new_root = rewrite_tree(root, ctx)

    new_tree = ET.ElementTree(new_root)
    ET.indent(new_tree, space='    ')

    buf = io.StringIO()
    new_tree.write(buf, encoding='unicode', xml_declaration=True)
    content = buf.getvalue()

    content = content.replace("encoding='utf-8'", "encoding='UTF-8'")

    nl = content.find('\n')
    if nl == -1:
        content = content + '\n' + XML_MODEL_PIS + '\n'
    else:
        content = content[:nl + 1] + XML_MODEL_PIS + '\n' + content[nl + 1:]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding='utf-8')
    return True

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(
        description="Fix MEI5 files to CDN/NEON-compatible format.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument('input',  nargs='?', help="Input MEI file")
    ap.add_argument('output', nargs='?', help="Output MEI file (default: <stem>_cdn.mei)")
    ap.add_argument('--batch',    metavar='DIR',  help="Process all *.mei in DIR")
    ap.add_argument('--iiif',     metavar='DIR',  default='IIIF',
                    help="Root of IIIF image tree (default: ./IIIF)")
    ap.add_argument('--out-dir',  metavar='DIR',  help="Output dir for batch mode")
    ap.add_argument('--count',    type=int, metavar='N',
                    help="Process at most N files (batch)")
    ap.add_argument('--in-place', action='store_true',
                    help="Overwrite originals (batch); use with care")
    args = ap.parse_args()

    iiif_root = Path(args.iiif) if Path(args.iiif).is_dir() else None
    if args.iiif and not iiif_root:
        print(f"Warning: IIIF dir '{args.iiif}' not found — surface lrx/lry omitted.",
              file=sys.stderr)

    if args.input and not args.batch:
        inp = Path(args.input)
        out = Path(args.output) if args.output else inp.parent / (inp.stem + '_cdn.mei')
        ok  = fix_file(inp, out, iiif_root)
        if ok:
            print(f"Written: {out}")
        sys.exit(0 if ok else 1)

    if args.batch:
        batch_dir = Path(args.batch)
        if not batch_dir.is_dir():
            sys.exit(f"Error: '{args.batch}' is not a directory.")
        files = sorted(batch_dir.glob("*.mei"))
        if not files:
            sys.exit(f"No *.mei files found in {batch_dir}")
        if args.count:
            files = files[:args.count]

        out_dir = Path(args.out_dir) if args.out_dir else None
        ok_count = 0
        for f in files:
            if args.in_place:
                out = f
            elif out_dir:
                out = out_dir / f.name
            else:
                out = f.parent / (f.stem + '_cdn.mei')

            ok = fix_file(f, out, iiif_root)
            if ok:
                ok_count += 1
                print(f"  ✓ {f.name} → {out}")
        print(f"\nDone: {ok_count}/{len(files)} files processed.")
        sys.exit(0 if ok_count == len(files) else 1)

    ap.print_help()
    sys.exit(1)


if __name__ == '__main__':
    main()
