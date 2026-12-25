import zipfile
import xml.etree.ElementTree as ET

NS = {"opf": "http://www.idpf.org/2007/opf"}

with zipfile.ZipFile("alice.epub") as book:
    opf_name = next(n for n in book.namelist() if n.endswith(".opf"))
    root = ET.fromstring(book.read(opf_name))

files = {}
for item in root.findall("opf:manifest/opf:item", NS):
    files[item.get("id")] = item.get("href")

number = 1
for ref in root.findall("opf:spine/opf:itemref", NS):
    item_id = ref.get("idref")
    print(number, files[item_id])
    number = number + 1

print("manifest items:", len(files))
print("spine items:", len(root.findall("opf:spine/opf:itemref", NS)))

import posixpath

XHTML = {"x": "http://www.w3.org/1999/xhtml"}

# File names in the manifest are relative to the .opf file's folder
chapter_path = posixpath.join(posixpath.dirname(opf_name), files["item4"])

with zipfile.ZipFile("alice.epub") as book:
    chapter = ET.fromstring(book.read(chapter_path))

# The title is in the <h2> tag
heading = chapter.find(".//x:h2", XHTML)
title = " ".join("".join(heading.itertext()).split())

# The story is in the <p> tags
paragraphs = []
for p in chapter.findall(".//x:p", XHTML):
    text = " ".join("".join(p.itertext()).split())
    paragraphs.append(text)

print(title)
print("paragraphs:", len(paragraphs))
print(paragraphs[0])