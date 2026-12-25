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