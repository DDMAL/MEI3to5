import os
import meichecker
import liberupdatev8

mei3_base = "Liber Usualis - mei3"
mei5_base = "MEI5-new"
iiif_base = "IIIF"
log_path = "liberbatchv8_results.txt"

error_message = ""

for subdir in sorted(os.listdir(mei3_base)):
    in_dir = os.path.join(mei3_base, subdir)
    if not os.path.isdir(in_dir):
        continue
    out_dir = os.path.join(mei5_base, subdir)
    iiif_dir = os.path.join(iiif_base, subdir)
    for file_name in sorted(os.listdir(in_dir)):
        if file_name.endswith("corr.mei"):
            in_path = os.path.join(in_dir, file_name)
            liberupdatev8.main(in_path, out_dir, iiif_dir)
            print(f"{file_name} has been updated")
            out_name = file_name[:-4] + " - mei5.mei"
            out_path = os.path.join(out_dir, out_name)
            errors = meichecker.main(out_path)
            error_message += f"{errors}\n"
            print(f"{file_name} has been checked")

with open(log_path, "w", encoding="utf-8") as f:
    f.write(error_message)

print(f"\nDone. Results written to {log_path}")
