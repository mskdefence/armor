#!/usr/bin/env python3
"""Generate reviewed English product translations; no git operations here."""
import argparse
import hashlib
import json
import os
import posixpath
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit, quote

STATE = ".translation-state.json"
START = "<!-- msk-language-links:start -->"
END = "<!-- msk-language-links:end -->"
BLOCK = re.compile(r"^" + re.escape(START) + r"\n.*?\n" + re.escape(END) + r"\n(?:\n)?", re.M | re.S)
# HTML attributes, common Markdown inline links/images and reference definitions.
HTML_LINK = re.compile(r'''(\b(?:href|src)\s*=\s*)(["'])(.*?)\2''', re.I)
MD_LINK = re.compile(r'''(\]\(\s*)(<[^>\n]+>|[^\s)]+)(?=\s|\))''')
REF_LINK = re.compile(r'''(^[ \t]*\[[^\]\n]+\]:[ \t]*)(<[^>\n]+>|[^\s]+)''', re.M)
PROTECTED = re.compile(
    r'''(?ms)^\s*```[^\n]*\n.*?^\s*```[ \t]*(?=\n|$)|^\s*~~~[^\n]*\n.*?^\s*~~~[ \t]*(?=\n|$)|'''
    r'''<!--.*?-->|</?[A-Za-z][A-Za-z0-9:-]*(?:\s+(?:[^<>"']|"[^"]*"|'[^']*')*?)?\s*/?>|'''
    r'''`+[^`\n]+`+|\]\(\s*(?:<[^>\n]+>|[^\s)]+)(?:[ \t]+["'][^\n]*?["'])?\s*\)|'''
    r'''^[ \t]*\[[^\]\n]+\]:[ \t]*(?:<[^>\n]+>|[^\s]+)|'''
    r'''https?://[^\s<>"'\])]+|&(?:#\d+|#x[0-9A-Fa-f]+|[A-Za-z]+);|'''
    r'''(?<!\w)[≤≥<>≈~±+−-]?[ \t]*\d+(?:[.,]\d+)*(?:[–−-]\d+(?:[.,]\d+)*)?|\d+|[≤≥±≈%°]|'''
    r'''^[ \t]*(?:#{1,6}[ \t]+|[-+*][ \t]+|>[ \t]*|\d+[.)][ \t]+)|'''
    r'''\*\*|__|~~|[\[\]|*_]|\r?\n'''
)
TOKEN = re.compile(r"⟦MSK\d{5}⟧")
CYRILLIC = re.compile(r"[\u0400-\u04ff]")
# Proper names and exact terminology are also protected with the glossary.
def digest(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def read(path):
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")

def body(s):
    result, count = BLOCK.subn("", s)
    if count > 1 or START in result or END in result:
        raise ValueError("Malformed or duplicate managed language block")
    return result

def lang_block(s, label, target):
    plain = body(s)
    # Never overwrite a manually created switch: require explicit removal or correction.
    if re.search(r"(?i)(?:\[(?:English version|Ukrainian version|Українська версія|Англійська версія)\]\(|>\s*(?:English version|Ukrainian version)\s*</a>)", plain):
        raise ValueError("Unmanaged language link exists; remove it manually before syncing")
    return f"{START}\n[{label}]({target})\n{END}\n\n" + plain

def rel(from_file, target):
    return quote(posixpath.relpath(target, posixpath.dirname(from_file)), safe="/.-_~")

def local_target(url, source):
    raw = url[1:-1] if url.startswith("<") and url.endswith(">") else url
    parts = urlsplit(raw)
    if parts.scheme or parts.netloc or raw.startswith(("#", "//")):
        return None
    if not parts.path:
        return None
    path = posixpath.normpath(posixpath.join(posixpath.dirname(source), unquote(parts.path)))
    if path.startswith("../") or path == ".." or path.startswith("/"):
        raise ValueError(f"Link escapes repository: {source}: {url}")
    return path, parts.query, parts.fragment

def map_links(text, fn):
    # Skip fenced code, inline code and HTML comments; they are examples, not navigation.
    ignored = [(m.start(), m.end()) for m in PROTECTED.finditer(text)
               if m.group().lstrip().startswith(("```", "~~~", "`", "<!--"))]
    def skip(i):
        return any(a <= i < b for a,b in ignored)
    # Do all replacements against original positions, then splice right-to-left.
    edits = []
    for pattern, group in [(HTML_LINK,3),(MD_LINK,2),(REF_LINK,2)]:
        for m in pattern.finditer(text):
            if not skip(m.start()):
                a,b=m.span(group)
                edits.append((a,b,fn(m.group(group))))
    for a,b,value in sorted(edits, reverse=True):
        text=text[:a]+value+text[b:]
    return text

def rebase(text, source, dest, english_paths):
    def change(url):
        result=local_target(url, source)
        if result is None:
            return url
        target, query, fragment=result
        # Fragments of translated headings may change; preserve source target for them.
        if not fragment and "en/"+target in english_paths:
            target="en/"+target
        new=rel(dest,target)
        if query: new+="?"+query
        if fragment: new+="#"+fragment
        return "<"+new+">" if url.startswith("<") else new
    return map_links(text, change)

def check_links(text, source, exists):
    errors=[]
    def check(url):
        target=local_target(url, source)
        if target and not exists(target[0]):
            errors.append(f"{source}: {url} -> {target[0]}")
        return url
    map_links(text, check)
    return errors

def protect(text, exact_names):
    if TOKEN.search(text):
        raise ValueError("Reserved placeholder already present")
    names = "|".join(re.escape(x) for x in sorted(exact_names,key=len,reverse=True) if x)
    regex = re.compile(PROTECTED.pattern + (r"|(?<!\w)(?:" + names + r")(?!\w)" if names else ""))
    values=[]
    def sub(m):
        values.append(m.group())
        return f"⟦MSK{len(values)-1:05d}⟧"
    return regex.sub(sub,text), values

def restore(output, values):
    expected=[f"⟦MSK{i:05d}⟧" for i in range(len(values))]
    if TOKEN.findall(output)!=expected:
        raise ValueError("Protected markup/numbers/links changed or reordered")
    raw=TOKEN.sub("",output)
    if PROTECTED.search(raw):
        raise ValueError("Translation introduced unprotected markup or numeric data")
    if CYRILLIC.search(raw):
        raise ValueError("Untranslated Cyrillic text remains")
    return TOKEN.sub(lambda m:values[int(m.group()[4:9])],output)

def chunks(text, limit=6500):
    # Split only on original line boundaries, never inside fenced code.
    current=[]; size=0; fence=None
    for line in text.splitlines(keepends=True):
        delim=re.match(r"^[ \t]*(```|~~~)",line)
        if size+len(line)>limit and current and not fence:
            yield "".join(current)
            current=[];size=0
        current.append(line);size+=len(line)
        if delim:
            if fence==delim.group(1):fence=None
            elif fence is None:fence=delim.group(1)
    if current: yield "".join(current)

def translate(text, ask, glossary):
    out=[]
    for chunk in chunks(text):
        if not CYRILLIC.search(chunk):
            out.append(chunk);continue
        masked, values=protect(chunk,glossary["preserve"])
        if not CYRILLIC.search(TOKEN.sub("",masked)):
            out.append(chunk);continue
        last=None
        for _ in range(2):
            try:
                candidate=ask(masked)
                out.append(restore(candidate,values))
                break
            except ValueError as e:
                last=e
        else: raise ValueError(f"Translation failed validation twice: {last}")
    return "".join(out)

def api_translator(root, model):
    from openai import OpenAI
    client=OpenAI(timeout=150.0,max_retries=3)
    prompt=read(root/"config/translation-prompt.txt")
    glossary=json.loads(read(root/"config/glossary.json"))
    def ask(masked):
        response=client.responses.create(
            model=model, instructions=prompt+"\nTerminology: "+json.dumps(glossary["terms"],ensure_ascii=False),
            input=masked, max_output_tokens=16000, store=False)
        if response.status!="completed" or not response.output_text:
            raise ValueError("API returned an incomplete or empty translation")
        return response.output_text
    return ask

def run(root, *, dry=False, limit=0, brand=None, model=None, ask=None, adopt=None):
    root=root.resolve()
    if not (root/"products").is_dir(): raise ValueError("Missing products/ directory")
    glossary=json.loads(read(root/"config/glossary.json"))
    state_path=root/STATE
    state=json.loads(read(state_path)) if state_path.exists() else {"version":1,"files":{}}
    if state.get("version")!=1:raise ValueError("Unsupported state version")
    entries=state["files"]
    files=sorted(p for p in (root/"products").rglob("*.md") if p.name.lower() not in {"readme.md","index.md"})
    sources={p.relative_to(root).as_posix():p for p in files}
    planned=[];conflicts=[]; unchanged=0
    for name,p in sources.items():
        if brand and name.split("/")[1]!=brand:continue
        if adopt and name!=adopt:continue
        if p.is_symlink():raise ValueError(f"Symlink unsupported: {name}")
        src=body(read(p))
        if not src.strip():raise ValueError(f"Empty article: {name}")
        target="en/"+name; dest=root/target
        if dest.is_symlink() or any(x.is_symlink() for x in dest.parents if x!=root):
            raise ValueError(f"Symlink destination: {target}")
        old=entries.get(name)
        if adopt:
            if not dest.is_file():raise ValueError(f"Cannot adopt missing translation: {target}")
            planned.append((name,src,"adopt"));continue
        if dest.exists() and (not old or digest(read(dest))!=old["en_sha256"]):
            conflicts.append(name);continue
        if old and not dest.exists():
            conflicts.append(name+" (translation deleted manually)");continue
        if old and old.get("manual") and old["source_sha256"]!=digest(src):
            conflicts.append(name+" (adopted manual translation requires review)");continue
        if old and old["source_sha256"]==digest(src):
            # Repair only missing managed source link; translation hash is unchanged.
            expected=lang_block(read(p),"English version",rel(name,target))
            if expected!=read(p):planned.append((name,src,"sync"))
            else:unchanged+=1
        else:planned.append((name,src,"translate"))
    if adopt and not planned:raise ValueError("Requested source not found")
    if limit:planned=planned[:limit]
    print(f"Found {len(sources)} articles; selected {len(planned)}; unchanged {unchanged}; conflicts {len(conflicts)}")
    for name,_,action in planned:print(f"  {action}: {name}")
    for c in conflicts:print(f"  PROTECTED (manual/untracked change): {c}")
    for orphan in sorted(set(entries)-set(sources)):print(f"  ORPHAN (not deleted): {orphan}")
    if dry:return len(planned)
    if not planned:return 0
    pending={}
    english_paths={("en/"+n) for n in sources if (root/"en"/n).is_file()}
    english_paths.update("en/"+n for n,_,_ in planned)
    if ask is None and any(a=="translate" for _,_,a in planned):
        ask=api_translator(root,model or os.environ.get("OPENAI_MODEL","gpt-6.1-terra"))
    for name,src,action in planned:
        dest="en/"+name
        if action=="translate":
            result=translate(src,ask,glossary)
            result=rebase(result,name,dest,english_paths)
        else:result=body(read(root/dest))
        en=lang_block(result,"Ukrainian version",rel(dest,name))
        uk=lang_block(read(root/name),"English version",rel(name,dest))
        pending[name]=uk;pending[dest]=en
        entries[name]={"source_sha256":digest(src),"en_sha256":digest(en),
                       "manual":action=="adopt" or (action=="sync" and entries.get(name,{}).get("manual",False))}
    exists=lambda n:n in pending or (root/n).exists()
    failures=[e for n,t in pending.items() for e in check_links(t,n,exists)]
    if failures:raise ValueError("Broken internal paths:\n"+"\n".join(failures[:30]))
    # Nothing is written until every selected translation passes validation.
    for n,t in pending.items():
        path=root/n;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(t,encoding="utf-8")
    state_path.write_text(json.dumps(state,indent=2,ensure_ascii=False,sort_keys=True)+"\n",encoding="utf-8")
    print(f"Written {len(pending)} language files and {STATE}; review before publishing.")
    return len(planned)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path.cwd())
    parser.add_argument("--dry-run",action="store_true")
    parser.add_argument("--limit",type=int,default=0,help="0 means all")
    parser.add_argument("--brand",help="Directory name under products/")
    parser.add_argument("--model")
    parser.add_argument("--adopt-existing",metavar="PRODUCT_PATH",help="Explicitly accept a manually reviewed English file; no API call")
    args=parser.parse_args()
    if args.limit<0:parser.error("limit must be nonnegative")
    try:run(args.root,dry=args.dry_run,limit=args.limit,brand=args.brand,model=args.model,adopt=args.adopt_existing)
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}",file=sys.stderr);return 1
    return 0
if __name__=="__main__":sys.exit(main())
