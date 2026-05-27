import os
import shutil
import liberupdatev5

BASE = os.path.dirname(os.path.abspath(__file__))
MEI3_BASE = os.path.join(BASE, "Liber Usualis - mei3")
MEI5_BASE = os.path.join(BASE, "Liber Usualis - mei5")

subdirs = ["0001 - 0780", "0781 - 1560", "1561 - 2340"]

total = 0
for subdir in subdirs:
    mei3_dir = os.path.join(MEI3_BASE, subdir)
    mei5_dir = os.path.join(MEI5_BASE, subdir)
    os.makedirs(mei5_dir, exist_ok=True)

    for fname in sorted(os.listdir(mei3_dir)):
        if not fname.endswith("corr.mei"):
            continue
        src = os.path.join(mei3_dir, fname)
        out_name = fname[:-4] + " - mei5.mei"
        out_tmp = os.path.join(mei3_dir, out_name)
        out_final = os.path.join(mei5_dir, out_name)

        os.chdir(mei3_dir)
        liberupdatev5.main(fname)
        shutil.move(out_tmp, out_final)
        total += 1
        print(f"[{total}] {subdir}/{fname} → mei5/{subdir}/{out_name}")

print(f"\nDone. {total} files converted.")
