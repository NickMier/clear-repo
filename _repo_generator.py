#!/usr/bin/env python3
"""
Builds a Kodi repository from the add-on folders next to this script.

For every folder containing an addon.xml it:
  - zips it to zips/<id>/<id>-<version>.zip (plus icon/fanart copies)
  - adds its addon.xml to addons.xml
Then writes addons.xml.md5, copies the repository add-on zip to the root,
and writes index.html so Kodi's "Add source" browser can see the zip.

Run it after every version bump, then commit and push.
"""
import hashlib
import os
import re
import shutil
import zipfile
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.abspath(__file__))
ZIPS = os.path.join(ROOT, "zips")
SKIP_DIRS = {".git", ".github", "__pycache__", ".idea", ".vscode", "zips"}
SKIP_EXT = {".pyc", ".pyo"}
SKIP_FILES = {".DS_Store", "Thumbs.db", ".gitignore"}


def addon_folders():
    for name in sorted(os.listdir(ROOT)):
        path = os.path.join(ROOT, name)
        if name in SKIP_DIRS or name.startswith(".") or not os.path.isdir(path):
            continue
        if os.path.isfile(os.path.join(path, "addon.xml")):
            yield name, path


def zip_addon(addon_id, version, src):
    out_dir = os.path.join(ZIPS, addon_id)
    # keep older zips (for rollback) but refresh the artwork copies
    if os.path.isdir(out_dir):
        for name in os.listdir(out_dir):
            p = os.path.join(out_dir, name)
            if os.path.isdir(p):
                shutil.rmtree(p)
            elif not name.endswith(".zip"):
                os.remove(p)
    os.makedirs(out_dir, exist_ok=True)
    zip_path = os.path.join(out_dir, f"{addon_id}-{version}.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for folder, dirs, files in os.walk(src):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for f in files:
                if f in SKIP_FILES or os.path.splitext(f)[1] in SKIP_EXT:
                    continue
                full = os.path.join(folder, f)
                arc = os.path.join(addon_id, os.path.relpath(full, src))
                zf.write(full, arc)
    # Kodi shows artwork in the repo browser before install. It looks for each
    # file at zips/<id>/<path given in addon.xml <assets>>, so copy them there.
    shutil.copy2(os.path.join(src, "addon.xml"), os.path.join(out_dir, "addon.xml"))
    assets = ET.parse(os.path.join(src, "addon.xml")).getroot().find(".//assets")
    for el in (assets if assets is not None else []):
        rel = (el.text or "").strip()
        a = os.path.join(src, rel)
        if rel and el.tag != "screenshot" and os.path.isfile(a):
            dest = os.path.join(out_dir, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(a, dest)
    return zip_path


def main():
    entries, repo_zips = [], []
    for name, path in addon_folders():
        with open(os.path.join(path, "addon.xml"), encoding="utf-8") as fh:
            xml = fh.read()
        root = ET.fromstring(xml.encode("utf-8"))
        addon_id, version = root.get("id"), root.get("version")
        if addon_id != name:
            print(f"WARNING: folder '{name}' has id '{addon_id}' - they should match")
        zp = zip_addon(addon_id, version, path)
        print(f"  {addon_id} {version}")
        entries.append(re.sub(r"<\?xml[^>]*\?>", "", xml).strip())
        if addon_id.startswith("repository."):
            repo_zips.append(zp)

    # Safety check: an add-on in this repo that requires another add-on in
    # this repo at a higher version than we publish can never be installed.
    versions, requires = {}, []
    for e in entries:
        r = ET.fromstring(e.encode("utf-8"))
        versions[r.get("id")] = r.get("version")
        requires += [(r.get("id"), i.get("addon"), i.get("version")) for i in r.iter("import")]

    def _v(x):
        return tuple(int(p) for p in re.findall(r"\d+", x)[:3])

    problems = [
        f"{who} needs {dep} {ver}, but the repo has {versions[dep]}"
        for who, dep, ver in requires
        if dep in versions and ver and _v(ver) > _v(versions[dep])
    ]
    if problems:
        raise SystemExit("Dependency problem, nothing built:\n  " + "\n  ".join(problems))

    addons_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<addons>\n'
                  + "\n\n".join(entries) + "\n</addons>\n")
    with open(os.path.join(ROOT, "addons.xml"), "w", encoding="utf-8") as fh:
        fh.write(addons_xml)
    with open(os.path.join(ROOT, "addons.xml.md5"), "w") as fh:
        fh.write(hashlib.md5(addons_xml.encode("utf-8")).hexdigest())

    # Repo zip at the root + index.html, so people can install via "Add source"
    links = []
    for zp in repo_zips:
        dest = os.path.join(ROOT, os.path.basename(zp))
        shutil.copy2(zp, dest)
        links.append(os.path.basename(zp))
    with open(os.path.join(ROOT, "index.html"), "w") as fh:
        fh.write("<!DOCTYPE html>\n<html><body>\n"
                 + "\n".join(f'<a href="{l}">{l}</a><br>' for l in links)
                 + "\n</body></html>\n")
    print("Done: addons.xml, addons.xml.md5, zips/, index.html")


if __name__ == "__main__":
    main()
