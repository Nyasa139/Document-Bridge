# Offline multilingual PDF search

The backend retrieves original PDF passages for questions in Hindi, Kannada, Tamil, Telugu, or Malayalam. Upload a selectable-text PDF and pass its `document_id` with each question. The Streamlit client can send the returned passages to local Sarvam and use the `source_id` and `page_number` for citations.

## Local setup

Use Python 3.11. Run the following from the project directory while connected to the internet. The BGE-M3 download includes about 2.3 GB of model weights. These commands install the CPU build of PyTorch.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install torch==2.9.1 --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe download_model.py
```

After setup, disconnect from the internet and start the backend. On macOS or Linux, use `python3.11` to create the environment and `.venv/bin/python` to run it.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend:app --host 127.0.0.1 --port 8000
```

The backend loads the encoder from `models/bge-m3` and stores its index in `data/chroma`. Set `BGE_MODEL_DIR` or `CHROMA_DATA_DIR` to use other local paths. Run one Uvicorn worker with the embedded Chroma database. Restarting with the same data directory preserves the document and source IDs. Its catalog lists previously indexed PDFs, and its `pdfs` subdirectory holds original files from new uploads. Byte-identical new uploads reuse the existing document ID. The API schema is available at `http://127.0.0.1:8000/openapi.json`.

Each chunk stays within a single PDF page and targets at most 900 characters with a short overlap. BGE-M3 embeds the original passage and the original question directly. The selected PDF's passages are all eligible for cosine search.

## API handoff for Person 2

| Request | Body | Success |
| --- | --- | --- |
| `POST /documents` | Multipart upload with the PDF in field `file` | `201` with `document_id` and `filename` after indexing |
| `GET /documents` | None | `200` with the saved list of document IDs and filenames |
| `POST /search` | JSON with `document_id` and `question` | `200` with `passages` in cosine similarity order |

Upload a PDF.

```powershell
curl.exe --fail-with-body -F "file=@rainwater-guide.pdf;type=application/pdf" http://127.0.0.1:8000/documents
```

Mock upload response.

```json
{
  "document_id": "d62bdaf1bb2f4306a238220469694c71",
  "filename": "rainwater-guide.pdf"
}
```

Send the `document_id` from the upload response in `POST /search`. This Telugu question asks how to collect rainwater.

```json
{
  "document_id": "d62bdaf1bb2f4306a238220469694c71",
  "question": "వర్షపు నీటిని ఎలా సేకరించాలి?"
}
```

Streamlit can call both endpoints with `httpx`.

```python
import httpx

with httpx.Client(base_url="http://127.0.0.1:8000", timeout=120, trust_env=False) as client:
    with open("rainwater-guide.pdf", "rb") as pdf:
        upload = client.post("/documents", files={"file": ("rainwater-guide.pdf", pdf, "application/pdf")})
    upload.raise_for_status()
    search = client.post("/search", json={
        "document_id": upload.json()["document_id"],
        "question": "వర్షపు నీటిని ఎలా సేకరించాలి?",
    })
    search.raise_for_status()
    passages = search.json()["passages"]
```

Mock search response with two Tamil passages. Page numbers count PDF pages from 1, including cover and blank pages. Treat each `source_id` as an opaque citation key.

```json
{
  "passages": [
    {
      "source_id": "d62bdaf1bb2f4306a238220469694c71:p2:c1",
      "text": "கூரையிலிருந்து வரும் மழைநீரைக் குழாய் வழியாகச் சேகரிப்புத் தொட்டிக்குக் கொண்டு செல்லலாம்.",
      "page_number": 2
    },
    {
      "source_id": "d62bdaf1bb2f4306a238220469694c71:p3:c1",
      "text": "தொட்டிக்குள் இலைகள் செல்லாமல் இருக்கக் குழாயில் ஒரு வடிகட்டியைப் பொருத்தவும்.",
      "page_number": 3
    }
  ]
}
```

| Condition | Response |
| --- | --- |
| Invalid or password-locked PDF | `400` with `detail` |
| PDF has no selectable text | `422` with `detail` explaining that OCR may be required |
| Blank or missing question | `422` with FastAPI validation details |
| Unknown document ID | `404` with `detail` |
| Fewer than three indexed passages | `200` with the available passages |

Search returns the closest passages even when a question is unanswerable. Person 2 can use the passages to judge whether the PDF supports an answer.

## Retrieval evaluation

The shared evaluation PDFs and labels are pending. [The evaluation handoff](EVALUATION.md) includes the per-language table and manifest format. Once the labeled set is available, run this command with the backend running.

```powershell
.\.venv\Scripts\python.exe evaluate.py path\to\questions.json --output data\evaluation
```

The command writes `report.md` with Hit@3 and timing by question language, `results.json` with rankings and times for every question, and `unanswerable.json` with the retrieved passages to hand to Person 2.

BGE-M3 dense encoder and Chroma configuration references are available in the [BGE-M3 model card](https://huggingface.co/BAAI/bge-m3) and [Chroma documentation](https://cookbook.chromadb.dev/core/configuration/).
