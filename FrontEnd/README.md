# Run the PDF question page on Windows

From the repository root, open PowerShell in `FrontEnd` and use Python 3.11.

```powershell
cd FrontEnd
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Install llama.cpp so `llama-server.exe` is available on your `PATH`. For real PDFs, start the retrieval service using the [backend setup](../README.md#local-setup) from a separate terminal at the repository root.

## Start the page
```powershell
.\.venv\Scripts\python -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```
Open http://127.0.0.1:8501. Sample passage mode uses a fixed library passage and still requires a running model to generate answers.

## Start the model in a second terminal
Run from FrontEnd. Keep the same cache location for the offline restart.
```powershell
$env:LLAMA_CACHE = "$PWD\models"
llama-server.exe -hf sarvamai/sarvam-30b-gguf:Q4_K_M --host 127.0.0.1 --port 8081 --ctx-size 4096
```
Alternatively, place all six GGUF shards together on the model drive and use `-m "FULL_PATH_TO_FIRST_SHARD"` in place of the -hf argument. After initial setup, restart with the same arguments plus `--offline`. The server loads the model into memory and serves local HTTP requests.

## Learn the flow in three tests
1. Choose Tamil library. Ask “நூலகம் எப்போது திறக்கிறது?” Check for 9 a.m. and open View source to verify the original sentence and page 1. Ask “நூலகம் எப்போது மூடுகிறது?” Check for an abstention and no citations.
2. Repeat with the same Tamil passage, asking “గ్రంథాలయం ఎప్పుడు తెరుచుకుంటుంది?” Verify that the Telugu answer cites the original Tamil.
3. Choose Hindi library. Ask “पुस्तकालय कब खुलता है?” Then ask in Kannada “ಗ್ರಂಥಾಲಯ ಯಾವಾಗ ತೆರೆಯುತ್ತದೆ?” Both answers should give 9 a.m. and display the Hindi passage. The answer language defaults to the question's script. To reply in another language, choose it under **Answer language** in **Ask Documents**. Python sends the original question and passages directly.

## Connect Person 1’s retrieval service
Base URL http://127.0.0.1:8000, overridable with PDF_API_URL before launching Streamlit. The backend in Document-Bridge uses these routes.

- POST /documents with multipart file field `file`. Return `{"document_id":"doc-1","filename":"library.pdf"}` after indexing.
- POST /search with `{"document_id":"doc-1","question":"ग्रंथालय कब खुलता है?"}`. Return `{"passages":[{"source_id":"p1","text":"पुस्तकालय सुबह 9 बजे खुलता है।","page_number":1}]}`. Up to three passages, unique string IDs, one-based PDF page numbers. No results uses an empty list.
- Choose Indexed PDF, upload, select the indexed document, and send the question. The document list is scoped to the current browser session. The app resolves citation text and page numbers from search results.

## Evaluation and offline demo

The website has three tabs. **Home** introduces the workflow. **Ask Documents** keeps the selected PDF and conversation when you switch tabs. **Performance** shows the results behind the dashboard and links retrieval metrics to question-level results.

See the [Performance results](PERFORMANCE_RESULTS.md) for the local 15-question run. The app looks for the backend evaluator’s `data/evaluation/results.json`. Set `RETRIEVAL_RESULTS_PATH` before starting Streamlit to display another run. When the shared report is unavailable, the app loads [the labeled fixture run](retrieval-smoke.json). Answer accuracy uses graded answerable cases from `evaluation.csv`. The fixture has no graded answers or complete passage-level relevance labels.
Fill evaluation.csv with the shared questions and verified answers, passages and page numbers before running. Use one row per case. Score correctness, language quality (including naturalness), citation support and page match, and abstention as pass/fail or N/A. Copy the displayed generation time, which excludes retrieval. For wrong answers, rerun client.generate(question, language, verified_passages) with manually verified source rows. A successful retry with missing evidence in the original search suggests a retrieval issue. Preserve both results.

Cache the model and Person 1's embedding dependencies. Restart both local services and the page, with Sarvam in offline mode. Disconnect the network, upload a fresh PDF, and repeat the same-language and cross-language checks. Record the actual answer and source page before marking a case passed.


## Offline read aloud

Click **Read aloud** after an answer appears. Indic Parler-TTS generates speech in the answer's language. Choose **0.85×** to slow down playback without generating the answer audio again. Use the audio player's play button if your browser blocks autoplay.

For a new speech setup, create a separate Python 3.11 environment with Parler-TTS, PyTorch, and SoundFile. Download the [Indic Parler-TTS model](https://huggingface.co/ai4bharat/indic-parler-tts) and the [FLAN-T5 large tokenizer](https://huggingface.co/google/flan-t5-large). Place the model folder beside `FrontEnd` as `indic-parler-tts` and place the FLAN-T5 `tokenizer.json` in `indic-parler-tts/description-tokenizer`. Point `PARLER_PYTHON` at that environment’s Python executable or use the defaults below.

The app starts a local worker in runtime/parler-cuda when that environment is installed and uses the NVIDIA GPU when CUDA is available. The .venv-parler environment next to FrontEnd provides CPU playback when the CUDA environment is absent. The worker reads the downloaded weights from indic-parler-tts and its style tokenizer from indic-parler-tts/description-tokenizer. Both folders stay local. Set PARLER_PYTHON or PARLER_MODEL_DIR before starting Streamlit if you keep the environment or files elsewhere.

The first request loads the model. Later answers reuse the loaded model, and replaying the same answer reuses its generated audio. The worker uses 8-bit decoder linear layers on supported CPUs. Set PARLER_INT8=0 before starting Streamlit to use the original CPU precision.

When an answer contains a possible duplicate English gloss in parentheses or square brackets, Read aloud checks it with local Sarvam before the first playback. Confirmed duplicates are skipped in the audio and remain visible in the written answer. The app keeps uncertain glosses. This applies to Hindi, Kannada, Tamil, Telugu, and Malayalam.

### Reading numbers

Read aloud uses the locally installed `indic-numtowords` dependency to spell out ordinary whole numbers and decimals in Hindi, Kannada, Tamil, Telugu, and Malayalam. The written answer keeps its digits. Within decimals, it reads the local word for the decimal point, preserves leading zeros, and reads the rest of the fractional digits as a number. For example, Telugu `3.05` is spoken as “మూడు చుక్క సున్నా ఐదు”. Date and time formats and common identifier formats are kept intact.

If updating an existing installation, rerun `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` while connected, then restart Streamlit. Number conversion runs offline after installation.

See the [15 Read aloud test results](READ_ALOUD_TEST_RESULTS.md) and use the [test PDF](number-playback-fixture.pdf) to reproduce the cases.

## Virtual keyboard

Type or paste a question directly, or click the keyboard icon beside the question and choose a keyboard language in the bottom panel. Use **Marks & numbers** for vowel signs and digits. Tap **Done** to return to the question. Use the native script for Hindi, Kannada, Tamil, Telugu, or Malayalam. The app detects the dominant supported script when **Answer language** is set to **Match question**. **Read aloud** follows the language of each answer. The keyboard dropdown changes the available keys.

## Offline voice questions

Click **Ask by voice**, choose the language you will speak, start the microphone recording, and stop when you finish. Click **Transcribe**, then check the editable transcript. Speak slowly and clearly and make a new recording if you are having trouble, or correct the text by hand. Click **Use question** to copy it into the question field, then click **Send**. **Read aloud** plays the answer in the detected question language.

For a new installation, install `requirements.txt` and download the multilingual model once while connected. Run the following from FrontEnd.

```powershell
.\.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-small', local_dir='models/whisper-small', allow_patterns=['*.json','model.bin','vocabulary.*'])"
```

Transcription runs locally from that directory. Set `WHISPER_MODEL_DIR` before starting Streamlit to use a different local model directory. Grant microphone access to the local app when your browser prompts.
