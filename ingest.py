import argparse
import hashlib
from pathlib import Path
# import fitz
from app.knowledge import ensure_index, embed
import pymupdf

from app.config import settings
print(f"OpenAI API Key: {settings.openai_api_key}")

def chunk(text, size=1100, overlap=200):
    text  =  ' '.join(text.split('\n'))
    step = size - overlap
    return [text[i:i + size] for i in range(0, len(text), step) if len(text[i:i + size]) > 80]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", default="data/Medical_book.pdf")
    args = parser.parse_args()
    pdf  = Path(args.pdf)
    if not pdf.exists():
        raise SystemError(f"PDF file {pdf} not found")

    index = ensure_index()
    with pymupdf.open(pdf) as doc:
        batch = []
        for page_number, page in enumerate(doc, start=1):
            for part, content in enumerate(chunk(page.get_text()), start=1):
                # Stable unique id for this chunk (same inputs → same id, safe to re-ingest)
                key = hashlib.sha256(f'{pdf.name}:{page_number}:{part}:{content}'.encode()).hexdigest()
                # Queue chunk: (pinecone id, text to embed, metadata returned on search)
                batch.append((key, content, {"page": page_number, "text": content, "file": pdf.name}))
                # Flush every 50 chunks to limit memory and API batch size
                if len(batch) >= 50:
                    vectors = embed([b[1] for b in batch])  # OpenAI embeddings for each chunk text
                    index.upsert(vectors=[{'id': b[0], 'values': v, 'metadata': b[2]} for b, v in zip(batch, vectors)])  # Write ids + vectors + metadata to Pinecone
                    batch = []  # Start next batch
            if page_number % 50 == 0:
                print(f"Indexed pages: {page_number}/{len(doc)}", flush =  True)
        if batch:
            vectors = embed([b[1] for b in batch])
            index.upsert(vectors =  [{'id': b[0], 'values': v, 'metadata': b[2]} for b , v in zip (batch, vectors)])
    print("Ingestion Complete")
    
if __name__ == "__main__":
    main()