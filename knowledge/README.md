# Knowledge base

General documents that **Ask this case** and the search box can use for every claim: claims guidelines, repair guides, fraud indicators.

| Folder | What is in it |
|---|---|
| `documents/` | The source files: PDF with selectable text, TXT or MD |
| `chunks/` | Made by the build command: each document's chunks with page, clause and saved vectors. Do not edit by hand |

To add, change or remove a document, edit `documents/`, then run:

```bash
python scripts/build_knowledge.py
```

In a Markdown file, use one heading per topic: each heading and the paragraph below it become one chunk. Lines that start with `>` are notes
to readers and are not indexed. The documents here now are synthetic, invented for the demo.

Commit both folders. The app fills ChromaDB from them on each computer, with no embedding calls for the saved documents.
Each question still needs one small embedding call, and the vectors are only reused with the same `OPENAI_EMBED_MODEL`.

**Do not put claim files here** (photos, estimates, statements). Upload those to their case, so one claim's facts never reach another.
**Do not add anything private or that you may not share:** whoever can read this repository can read these files.
