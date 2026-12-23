#!/usr/bin/env python3
"""Offline path audit for product articles; no network requests."""
import argparse
from pathlib import Path
import sys
from translate_products import read, check_links, map_links, START, END, body, rel

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path.cwd())
    root=p.parse_args().root.resolve()
    files=[x for folder in ("products","en/products") for x in (root/folder).rglob("*.md")]
    errors=[]; external=set(); pairs=0
    for f in files:
        name=f.relative_to(root).as_posix()
        text=read(f)
        try:
            errors.extend(check_links(text,name,lambda path:(root/path).exists()))
            def collect(url):
                if url.startswith(("https://","http://")):external.add(url)
                return url
            map_links(text,collect)
            if START in text or END in text:
                plain=body(text)
                other=name.removeprefix("en/") if name.startswith("en/") else "en/"+name
                if not (root/other).is_file():
                    errors.append(f"{name}: missing language counterpart")
                else:
                    expected=rel(name,other)
                    if expected not in text[:text.index(END)]:
                        errors.append(f"{name}: incorrect language link")
                    if START not in read(root/other):
                        errors.append(f"{name}: reciprocal managed language block missing")
                    if name.startswith("en/"):pairs+=1
        except ValueError as e:errors.append(f"{name}: {e}")
    print(f"Audited {len(files)} articles; {pairs} linked pairs; {len(external)} unique external URLs (not fetched).")
    for e in errors:print(e,file=sys.stderr)
    return int(bool(errors))
if __name__=="__main__":sys.exit(main())
