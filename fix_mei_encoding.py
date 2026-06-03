#!/usr/bin/env python3
"""
fix_mei_encoding.py — Post-process MEI5 files to match CDN (NEON-compatible) encoding.

Fixes applied
-------------
1.  Namespace: syllable, neume, nc, divLine, episema, signifLeft, syl, liquescent
    → moved into http://www.music-encoding.org/ns/mei
2.  facs values: prepend # where missing
3.  Root <mei>: meiversion="5.1"; <?xml-model?> PIs inserted before root
4.  <staffDef>: notationtype, lines, clef.shape, clef.line added
5.  <facsimile>: type="transcription" added
6.  <surface>: lrx/lry from IIIF image; <graphic> child removed
7.  <pb>: n attribute replaced with facs="#<surface-id>"
8.  <neume>: type and facs attributes removed
9.  <nc>: neume's facs moved to first <nc> child
10. <mdiv>: type attribute removed
11. div/lg/l block inside <section> removed

Usage
-----
Single file:
    python fix_mei_encoding.py INPUT.mei [OUTPUT.mei] [--iiif IIIF_DIR]

Batch (N files from a subdirectory):
    python fix_mei_encoding.py --batch "Liber Usualis - mei5/0781 - 1560" \\
        --count 2 --out-dir fixed_output --iiif IIIF

In-place overwrite (be careful):
    python fix_mei_encoding.py --batch DIR --in-place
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

# Elements the old conversion script emitted without any namespace
NO_NS_TAGS = frozenset([
    'syllable', 'neume', 'nc', 'divLine',
    'episema', 'signifLeft', 'syl', 'liquescent',
])

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def local(tag: str) -> str:
    """Strip namespace from tag, returning local name."""
    return tag.split('}')[-1] if '}' in tag else tag


def mei(name: str) -> str:
    return f"{MEI_Q}{name}"


def xml_id(elem) -> str:
    return elem.get(f"{XML_Q}id", "")


def ensure_hash(val: str) -> str:
    """Return val with a leading # if not already present."""
    if val and not val.startswith('#'):
        return '#' + val
    return val


# ---------------------------------------------------------------------------
# Image dimensions from IIIF folder
# ---------------------------------------------------------------------------

def get_image_dims(iiif_root: Path, file_number: int):
    """Return (width, height) of the IIIF image for *file_number*, else (None, None)."""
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
    """
    Walk the tree once and gather everything the rewrite pass needs.
    Returns a dict:
        surface_id   – xml:id of the <surface> element
        clef_shape   – shape from the first <clef>
        clef_line    – line from the first <clef>
        img_width    – image pixel width (or None)
        img_height   – image pixel height (or None)
        neume_facs   – { neume_xml_id: '#zone-id' }
    """
    ctx = {
        'surface_id': None,
        'clef_shape': 'C',
        'clef_line':  '3',
        'img_width':  None,
        'img_height': None,
        'neume_facs': {},
    }

    found_clef = False
    for elem in root.iter():
        ln = local(elem.tag)

        if ln == 'surface' and ctx['surface_id'] is None:
            ctx['surface_id'] = xml_id(elem)

        elif ln == 'clef' and not found_clef:
            ctx['clef_shape'] = elem.get('shape', 'C')
            ctx['clef_line']  = elem.get('line', '3')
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
# Recursive tree rewrite
# ---------------------------------------------------------------------------

def rewrite(elem, ctx: dict, parent_ln: str = None, nc_facs: str = None):
    """
    Return a corrected copy of *elem*, or None to delete the element.

    nc_facs – facs value to assign to this element when it is an <nc>
              that is the first child of a <neume> (passed from the parent call).
    """
    ln = local(elem.tag)

    # ---- Deletion rules ----
    if ln == 'graphic' and parent_ln == 'surface':
        return None
    if ln in ('div', 'lg', 'l') and parent_ln == 'section':
        return None

    # ---- Tag (ensure MEI namespace) ----
    new_tag = mei(ln) if ln in NO_NS_TAGS else elem.tag

    # ---- Attribute fixes ----
    attrib = {}
    for k, v in elem.attrib.items():
        if k == 'facs':
            v = ensure_hash(v)
        attrib[k] = v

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

    elif ln == 'neume':
        attrib.pop('type', None)
        attrib.pop('facs', None)

    elif ln == 'nc' and nc_facs:
        attrib['facs'] = nc_facs

    # ---- Build element ----
    new_elem = ET.Element(new_tag, attrib)
    new_elem.text = elem.text
    new_elem.tail = elem.tail

    # ---- Recurse into children ----
    if ln == 'neume':
        # The neume's own facs value goes to the FIRST nc child only.
        this_nc_facs = ctx['neume_facs'].get(xml_id(elem))
        first_nc_done = False
        for child in elem:
            cln = local(child.tag)
            child_nc_facs = None
            if cln == 'nc' and not first_nc_done:
                child_nc_facs = this_nc_facs
                first_nc_done = True
            new_child = rewrite(child, ctx, parent_ln=ln, nc_facs=child_nc_facs)
            if new_child is not None:
                new_elem.append(new_child)
    else:
        for child in elem:
            new_child = rewrite(child, ctx, parent_ln=ln)
            if new_child is not None:
                new_elem.append(new_child)

    return new_elem


# ---------------------------------------------------------------------------
# File-level entry point
# ---------------------------------------------------------------------------

def fix_file(input_path: Path, output_path: Path, iiif_root: Path = None) -> bool:
    """
    Read *input_path*, apply all fixes, write to *output_path*.
    Returns True on success, False on error.
    """
    ET.register_namespace("", MEI_NS)
    ET.register_namespace("xml", XML_NS)

    try:
        tree = ET.parse(str(input_path))
    except ET.ParseError as exc:
        print(f"  ✗ Parse error in {input_path.name}: {exc}", file=sys.stderr)
        return False

    root = tree.getroot()

    # Derive file number from filename (e.g. "0781_corr - mei5.mei" → 781)
    m = re.match(r'^(\d+)', input_path.stem)
    file_number = int(m.group(1)) if m else None

    ctx = collect_context(root, iiif_root, file_number)

    new_root = rewrite(root, ctx)

    new_tree = ET.ElementTree(new_root)
    ET.indent(new_tree, space='    ')

    buf = io.StringIO()
    new_tree.write(buf, encoding='unicode', xml_declaration=True)
    content = buf.getvalue()

    # Normalise encoding declaration to uppercase UTF-8
    content = content.replace("encoding='utf-8'", "encoding='UTF-8'")

    # Insert <?xml-model?> PIs after the XML declaration (first line)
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
        description="Fix MEI5 encoding issues to match CDN/NEON conventions.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument('input', nargs='?',
                    help="Input MEI file (single-file mode)")
    ap.add_argument('output', nargs='?',
                    help="Output MEI file (defaults to <stem>_fixed.mei alongside input)")
    ap.add_argument('--batch', metavar='DIR',
                    help="Process all *.mei files in DIR")
    ap.add_argument('--iiif', metavar='DIR', default='IIIF',
                    help="Root of the IIIF image tree (default: ./IIIF)")
    ap.add_argument('--out-dir', metavar='DIR',
                    help="Output directory for batch mode (default: same as input)")
    ap.add_argument('--count', type=int, metavar='N',
                    help="Process at most N files (batch mode)")
    ap.add_argument('--in-place', action='store_true',
                    help="Overwrite originals (batch mode); use with care")
    args = ap.parse_args()

    iiif_root = Path(args.iiif) if Path(args.iiif).is_dir() else None
    if args.iiif and not iiif_root:
        print(f"Warning: IIIF directory '{args.iiif}' not found — "
              "surface lrx/lry will be omitted.", file=sys.stderr)

    # ---- Single-file mode ----
    if args.input and not args.batch:
        inp = Path(args.input)
        out = Path(args.output) if args.output else inp.parent / (inp.stem + '_fixed.mei')
        ok = fix_file(inp, out, iiif_root)
        if ok:
            print(f"Written: {out}")
        sys.exit(0 if ok else 1)

    # ---- Batch mode ----
    if args.batch:
        batch_dir = Path(args.batch)
        if not batch_dir.is_dir():
            print(f"Error: '{args.batch}' is not a directory.", file=sys.stderr)
            sys.exit(1)

        files = sorted(batch_dir.glob("*.mei"))
        if not files:
            print(f"No *.mei files found in {batch_dir}", file=sys.stderr)
            sys.exit(1)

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
                out = f.parent / (f.stem + '_fixed.mei')

            ok = fix_file(f, out, iiif_root)
            if ok:
                ok_count += 1
                print(f"  ✓ {f.name} → {out}")
            # errors already printed inside fix_file

        print(f"\nDone: {ok_count}/{len(files)} files processed successfully.")
        sys.exit(0 if ok_count == len(files) else 1)

    ap.print_help()
    sys.exit(1)


if __name__ == '__main__':
    main()
