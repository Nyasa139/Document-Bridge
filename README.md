# Offline multilingual PDF search

The backend retrieves original PDF passages for questions in Hindi, Kannada, Tamil, Telugu, or Malayalam. Upload a selectable-text or scanned PDF and pass its `document_id` with each question. The Streamlit client can send the returned passages to local Sarvam and use the `source_id` and `page_number` for citations.

## Public demo

[Open Document Bridge](https://laptop-253v4asr.tail96eabf.ts.net:8443/)

The demo is available while the host laptop and app are running.

## Local setup

Use Python 3.11. Run the following from the project directory while connected to the internet. The BGE-M3 download includes about 2.3 GB of model weights. These commands install the CPU build of PyTorch.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install torch==2.9.1 --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe download_model.py
.\.venv\Scripts\python.exe download_model.py --reranker
```

After setup, disconnect from the internet and start the backend. On macOS or Linux, use `python3.11` to create the environment and `.venv/bin/python` to run it.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend:app --host 127.0.0.1 --port 8000
```

The backend loads the encoder from `models/bge-m3` and stores its index in `data/chroma`. Set `BGE_MODEL_DIR` or `CHROMA_DATA_DIR` to use other local paths. Run one Uvicorn worker with the embedded Chroma database. Restarting with the same data directory preserves document and source IDs. Its `pdfs` subdirectory holds original files from new uploads. Byte-identical uploads can reuse an index while keeping each browser's library, filenames, and upload jobs independent. The API schema is available at `http://127.0.0.1:8000/openapi.json`.

## Hosting an internal demo

Run Streamlit, this FastAPI service, and the local Sarvam `llama.cpp` server on the same host. Keep FastAPI and Sarvam bound to loopback. Serve only the Streamlit site to users, behind an HTTPS proxy that forwards WebSockets, and restrict access to the demo audience. Use persistent storage for `CHROMA_DATA_DIR` and `DOCUMENT_BRIDGE_HISTORY_PATH`. Provision the BGE-M3, Sarvam, OCR, and optional speech model files on the host before disconnecting from the internet. See the [frontend setup](FrontEnd/README.md) for the remaining model paths and offline checks.

Check the HTTPS site from a phone and a desktop, including uploads, a sourced answer, microphone permissions, and Read aloud. Restart the services and verify that each browser still sees its own library and history. Before a public rollout, validate concurrent indexing and generation on the target hardware and define upload quotas, rate limits, retention, and account recovery or deletion if the service will support those features.

For Kannada PDFs that use a legacy Nudi font without a Unicode mapping, install the [ascii2unicode converter](https://github.com/aravindavk/ascii2unicode) locally. Place its `knconverter` file at `runtime/ascii2unicode/knconverter` or set `NUDI_CONVERTER_PATH` to the file. The backend converts the extracted text before indexing. The conversion runs offline and preserves the PDF page numbers.

### Scanned PDFs

This package includes six OCR languages under models/tessdata. Skip the language downloads if those files are already present. Pages with readable text use pypdf. Scans and suspected broken text use OCR. Blank pages are skipped. Re-upload older PDFs after restarting the backend to refresh their indexes. A readable text layer can cause text inside embedded illustrations to be skipped.

Install the Python packages from `requirements.txt` on the backend. Download the
`hin`, `kan`, `tam`, `tel`, `mal`, and `eng` traineddata files from
[Tesseract tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0)
once, and put them in `models/tessdata`. Use `OCR_TESSDATA_DIR` if the files are
stored elsewhere. At upload time, pages without readable selectable text are
rendered and recognized locally. OCR passages keep their original PDF page number
and carry an OCR label in source citations.

Each chunk stays within a single PDF page and an inferred section. The index keeps the original text, page number, section heading, document ID, and chunk ID. Paragraphs group complete sentences when possible. A recognized heading also informs retrieval while the citation shows the original body text. Readable text is extracted directly. Image pages and pages with broken text mappings use the local OCR path.

Search combines BGE-M3 cosine retrieval from Chroma with Unicode-aware BM25 and reciprocal rank fusion. Local Sarvam can translate a question directly into the source language when appropriate. Both forms contribute to the search. A local BGE reranker scores up to 18 candidates. The backend returns up to three passing passages from the strongest section using the score limits in `rag_calibration.json`. The model scores are ranking logits, not calibrated confidence percentages. For a translated query, a weaker score can qualify only if the best page leads the next page by a minimum margin. The limits were tuned on a small local validation set. If translation fails, a separate fallback can return a supporting sentence from the best dense page when that page clearly leads and the sentence passes its own relevance check. A response with no passing passages has an empty `passages` list. The uploaded PDF and citation page numbering use the existing API contract.

The default reranker download is the CPU INT8 ONNX export of `BAAI/bge-reranker-v2-m3`. Use `--reranker --fp32` for the original weight format. The backend uses local model files at runtime. `BGE_RERANKER_DIR` overrides the installed model directory and `RAG_CALIBRATION_PATH` points to a score configuration calibrated for your runtime and documents.

## Rebuild and check saved indexes

Stop the PDF backend before copying its persistent data directory. Copy the entire directory, including `chroma.sqlite3`, its index directories, `document-library.sqlite3`, and `pdfs`. Keep the original copy as a backup. Run the rebuild on the copy, then point the backend's `CHROMA_DATA_DIR` at it after verification. Existing workspace ownership, saved PDF names, and document IDs are retained. Originals that are no longer archived keep their existing chunks until the original PDF is uploaded again. Repeat uploads check freshly extracted text before reusing an index.

```powershell
.\.venv\Scripts\python.exe rebuild_indexes.py --data-dir C:\path\to\chroma-copy
$env:CHROMA_DATA_DIR = 'C:\path\to\chroma-copy'
.\.venv\Scripts\python.exe -m uvicorn backend:app --host 127.0.0.1 --port 8000
```

Set `RAG_DEBUG=1` before startup to put the candidate page, section, cosine similarities, fusion score, reranker score, and selected context in the local backend log. The selected context contains PDF text. Enable this only for local debugging with documents you are permitted to inspect.

`verify_rag.py manifest.json --output retrieval.json` checks retrieval independently. The manifest contains `documents` (aliases to local PDF paths) and `cases` with `id`, `document`, `language`, `question`, and `expected_pages` (empty for an unanswerable question). Use `--answers --frontend-client FrontEnd --output answers.json` to also run local Sarvam. Compare the generated answers and citations against a separate answer key. Retrieval hits and correctly grounded answers are distinct results.

## Backend API

Every document, search, vocabulary, and indexing-job request needs the `X-Document-Bridge-Workspace` header. Streamlit sends it automatically. An API client should generate a private token once, such as `python -c "from secrets import token_hex; print(token_hex(32))"`, and reuse it across that client's requests. Treat it like a credential. Unknown and foreign document or job IDs both return `404`. Existing files indexed before workspace support have no assignment until uploaded into a workspace.

| Request | Body | Success |
| --- | --- | --- |
| `POST /documents` | Multipart upload with the PDF in field `file` | `201` with `document_id` and `filename` after indexing |
| `GET /documents` | None | `200` with the saved list of document IDs and filenames |
| `POST /search` | JSON with `document_id` and `question` | `200` with the `passages` that passed relevance filtering, in reranker order |

Upload a PDF.

```powershell
curl.exe --fail-with-body -H "X-Document-Bridge-Workspace: $env:DOCUMENT_BRIDGE_WORKSPACE_TOKEN" -F "file=@rainwater-guide.pdf;type=application/pdf" http://127.0.0.1:8000/documents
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
from os import environ

headers = {"X-Document-Bridge-Workspace": environ["DOCUMENT_BRIDGE_WORKSPACE_TOKEN"]}
with httpx.Client(base_url="http://127.0.0.1:8000", timeout=120, trust_env=False, headers=headers) as client:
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

## Start Document Bridge on Windows

Complete [Local setup](#local-setup) and the [frontend setup](FrontEnd/README.md) first. Download the model files before going offline. Open three PowerShell windows at the repository root and keep them open while the app runs.

### 1. Start the PDF backend

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
.\.venv\Scripts\python.exe -m uvicorn backend:app --host 127.0.0.1 --port 8000
```

If you already use a custom `CHROMA_DATA_DIR`, set it to the same folder before starting the backend so the app can find your saved PDFs.

### 2. Start Sarvam

Keep all the downloaded Sarvam-30B GGUF shards in one folder. Replace the path below with the path to the first shard.

```powershell
Set-Location .\FrontEnd
$gguf = 'C:\path\to\sarvam-30b-Q4_K_M.gguf-00001-of-00006.gguf'
.\runtime\llama-server.exe -m $gguf --host 127.0.0.1 --port 8081 --ctx-size 4096 --offline
```

If you installed llama.cpp separately, use `llama-server` in place of `.\runtime\llama-server.exe`.

### 3. Start Streamlit

```powershell
Set-Location .\FrontEnd
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --browser.gatherUsageStats false
```

If you already use a custom `DOCUMENT_BRIDGE_HISTORY_PATH`, keep the same path to preserve history. Once the services are ready, open [Document Bridge locally](http://127.0.0.1:8501/) and ask a question. The [public demo](#public-demo) requires an internet connection on the host laptop.

### 4. Start the public link with Tailscale Funnel

After Document Bridge opens locally, make sure Tailscale is installed, signed in, and connected on the host laptop. Open a fourth PowerShell window and run:

```powershell
tailscale funnel --bg --https=8443 http://127.0.0.1:8501
tailscale funnel status
```

If Tailscale prompts you to enable Funnel, open the approval link it prints, enable Funnel for the device, then rerun the start command. Share the public HTTPS URL shown in the output. Using port `8443` on the demo laptop matches the [public demo link](#public-demo). Keep the host laptop awake and connected to the internet, with the PDF backend, Sarvam, and Streamlit running.

To stop sharing Document Bridge publicly, run:

```powershell
tailscale funnel --bg --https=8443 off
```

[Tailscale Funnel command reference](https://tailscale.com/docs/reference/tailscale-cli/funnel)
