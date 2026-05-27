import os
from lxml import etree

mei5_base = "Liber Usualis - mei5"
log_path = "validation_results.txt"

schema_doc = etree.parse("mei-Neumes2.rng")
relaxng = etree.RelaxNG(schema_doc)

results = {}

for subdir in sorted(os.listdir(mei5_base)):
    subdir_path = os.path.join(mei5_base, subdir)
    if not os.path.isdir(subdir_path):
        continue
    for fname in sorted(os.listdir(subdir_path)):
        if not fname.endswith("mei5.mei"):
            continue
        fpath = os.path.join(subdir_path, fname)
        try:
            doc = etree.parse(fpath)
            relaxng.validate(doc)
            errors = str(relaxng.error_log)
        except Exception as e:
            errors = f"PARSE ERROR: {e}"
        results[fname] = errors

total = len(results)
failed = sum(1 for v in results.values() if v)

with open(log_path, "w", encoding="utf-8") as f:
    for fname, errors in results.items():
        if errors:
            f.write(f"ERRORS in {fname}:\n{errors}\n\n")
        else:
            f.write(f"OK: {fname}\n")
    f.write(f"\n--- Summary: {failed}/{total} files have validation errors ---\n")

print(f"Done. Results written to {log_path}")
