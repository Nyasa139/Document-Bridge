# Run the PDF question page on Windows

Open PowerShell in C:\Users\abhin\BEL-Project\FrontEnd. The project has a Python 3.11 environment and a portable CPU build of llama.cpp in runtime. To recreate the Python environment, run `py -3.11 -m venv .venv` followed by `.\.venv\Scripts\python -m pip install -r requirements.txt`.

## Start the page
```powershell
.\.venv\Scripts\python -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```
Open http://127.0.0.1:8501. Sample passage mode uses a fixed library passage and still requires a running model to generate answers.

## Start the model in a second terminal
Run from FrontEnd. Keep the same cache location for the offline restart.
```powershell
$env:LLAMA_CACHE = "$PWD\models"
.\runtime\llama-server.exe -hf sarvamai/sarvam-30b-gguf:Q4_K_M --host 127.0.0.1 --port 8081 --ctx-size 4096
```
Alternatively, place all six GGUF shards together on the model drive and use `-m "FULL_PATH_TO_FIRST_SHARD"` in place of the -hf argument. After initial setup, restart with the same arguments plus `--offline`. The server loads the model into memory and serves local HTTP requests.

## Learn the flow in three tests
1. Choose Tamil library. Ask “நூலகம் எப்போது திறக்கிறது?” Check for 9 a.m. and open View source to verify the original sentence and page 1. Ask “நூலகம் எப்போது மூடுகிறது?” Check for an abstention and no citations.
2. Repeat with the same Tamil passage, asking “గ్రంథాలయం ఎప్పుడు తెరుచుకుంటుంది?” Verify that the Telugu answer cites the original Tamil.
3. Choose Hindi library. Ask “पुस्तकालय कब खुलता है?” Then ask in Kannada “ಗ್ರಂಥಾಲಯ ಯಾವಾಗ ತೆರೆಯುತ್ತದೆ?” Both answers should give 9 a.m. and display the Hindi passage. The answer follows the question's script when one of the five supported languages is detected. The language setting provides a fallback for ambiguous input. The backend searches the original question and can also search a local translation into the source language.

## Connect Person 1’s retrieval service
Base URL http://127.0.0.1:8000, overridable with PDF_API_URL before launching Streamlit. The backend in Document-Bridge uses these routes.

- POST /documents with multipart file field `file`. Return `{"document_id":"doc-1","filename":"library.pdf"}` after indexing.
- GET /documents returns the saved document list with each document ID and filename.
- POST /search with `{"document_id":"doc-1","question":"ग्रंथालय कब खुलता है?"}`. Return `{"passages":[{"source_id":"p1","text":"पुस्तकालय सुबह 9 बजे खुलता है।","page_number":1}]}`. Up to three passages, unique string IDs, one-based PDF page numbers. No results uses an empty list.
- Choose Indexed PDF, upload, select the indexed document, and send the question. The Saved PDF dropdown loads the backend library. Open the app again and choose a saved document to ask more questions. The app resolves citation text and page numbers from search results.


## Saved PDFs and question history

Each browser profile opens its own workspace automatically. Saved PDFs, questions, answers, and ratings persist when that browser returns to the same site address. A different device or browser profile starts with an empty workspace. Clearing site storage, closing a private browsing session, or using a different site address gives you a new workspace. Two people using the same browser profile share that profile's workspace.

The PDF backend stores newly uploaded originals in the `pdfs` folder under its Chroma data directory. It can reuse an index for identical file bytes. Data saved before this change remains on disk without a browser assignment. Upload older PDFs once from your browser to add them to your workspace. The previous shared history stays archived in the original SQLite table.

Keep using the same `CHROMA_DATA_DIR` when restarting the backend. On this machine the running service uses this folder:

```powershell
$env:CHROMA_DATA_DIR = "C:\Users\abhin\Documents\Codex\2026-12-11\project-summary-to-share-with-person\work\chroma"
```

**History** records each submitted question, PDF, answer language, outcome, retrieved pages, and retrieval, generation, and total time. Open an entry to review the answer and its original sources. Filter by PDF and click **Ask this PDF** to return to it. The server stores history in `data/history.sqlite3` under FrontEnd and looks up rows for the current browser workspace. Set `DOCUMENT_BRIDGE_HISTORY_PATH` before startup to use another file. The **Performance** tab shows the shared labeled evaluation results.

## Evaluation and offline demo
Fill evaluation.csv with the shared questions and verified answers, passages and page numbers before running. Use one row per case. Score correctness, language quality (including naturalness), citation support and page match, and abstention as pass/fail or N/A. Copy the displayed generation time, which excludes retrieval. For wrong answers, rerun client.generate(question, language, verified_passages) with manually verified source rows. A successful retry with missing evidence in the original search suggests a retrieval issue. Preserve both results.

Cache the model and Person 1's embedding dependencies. Restart both local services and the page, with Sarvam in offline mode. Disconnect the network, upload a fresh PDF, and repeat the same-language and cross-language checks. Record the actual answer and source page before marking a case passed.


On the **Performance** tab, the app looks for the backend evaluator's `data/evaluation/results.json`. Set `RETRIEVAL_RESULTS_PATH` before launching Streamlit to point at another run. Until the shared report is available, the tab shows the labeled equipment fixture run in `retrieval-smoke.json`. The fixture measures retrieval. Graded answer accuracy appears when `evaluation.csv` has pass/fail correctness labels for answerable questions.

## Offline read aloud

Click **Read aloud** after an answer appears. Indic Parler-TTS generates speech in the answer's language. Choose **0.85×** to slow down playback without generating the answer audio again. Use the audio player's play button if your browser blocks autoplay.

The app starts a local worker in runtime/parler-cuda when that environment is installed and uses the NVIDIA GPU when CUDA is available. The .venv-parler environment next to FrontEnd provides CPU playback when the CUDA environment is absent. The worker reads the downloaded weights from indic-parler-tts and its style tokenizer from indic-parler-tts/description-tokenizer. Both folders stay local. Set PARLER_PYTHON or PARLER_MODEL_DIR before starting Streamlit if you keep the environment or files elsewhere.

The first request loads the model. Later answers reuse the loaded model, and replaying the same answer reuses its generated audio. The worker uses 8-bit decoder linear layers on supported CPUs. Set PARLER_INT8=0 before starting Streamlit to use the original CPU precision.

## Virtual keyboard

Type or paste a question directly, or click the keyboard icon beside the question and choose a keyboard language in the bottom panel. Use **Marks & numbers** for vowel signs and digits. Tap **Done** to return to the question. Use the native script for Hindi, Kannada, Tamil, Telugu, or Malayalam. The app detects the dominant supported script when Answer language is set to **Match question**. **Read aloud** follows the language of each answer. The keyboard dropdown changes the available keys.

## Offline voice questions

Click **Ask by voice**, choose the language you will speak, start the microphone recording, and stop when you finish. Click **Transcribe**, then check the editable transcript. Speak slowly and clearly and make a new recording if you are having trouble, or correct the text by hand. Click **Use question** to copy it into the question field, then click **Send**. **Read aloud** plays the answer in the detected question language.

Ask by voice uses IndicConformer 600M INT8 with CPU inference. Install the requirements and a CPU build of PyTorch in the Streamlit Python environment. Download the model files once while connected. Run this from FrontEnd.

```powershell
.\.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('hazardscarn10/indic-conformer-600m-int8', revision='973848d5f52d7f7dd78adec277d33a4037fe9066', local_dir='models/indic-conformer', allow_patterns=['assets/encoder.onnx','assets/ctc_decoder.onnx','assets/preprocessor.ts','assets/language_masks.json','assets/vocab.json'])"
```

Transcription loads those files locally. Set `INDIC_ASR_MODEL_DIR` before starting Streamlit if you store them elsewhere. Choose the language you are speaking and grant microphone access to the local app when the browser prompts.
