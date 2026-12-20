# Shared retrieval evaluation

The shared PDFs and labels are pending. The benchmark requires 20 answerable and 5 unanswerable questions across the five languages.

| Question language | Answerable | Unanswerable | Hit@3 | Mean retrieval (ms) | Median retrieval (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hindi | — | — | — | — | — |
| Kannada | — | — | — | — | — |
| Tamil | — | — | — | — | — |
| Telugu | — | — | — | — | — |
| Malayalam | — | — | — | — | — |
| Overall | 20 planned | 5 planned | — | — | — |

The manifest example shows two answerable cross-language questions and one unanswerable question. PDF paths are relative to the manifest. For each answerable question, label an exact, distinctive source excerpt short enough to fit inside one chunk and its 1-based PDF page. Set `expected` to `null` for each unanswerable question.

```json
{
  "questions": [
    {
      "id": "kn-01",
      "language": "kn",
      "pdf": "pdfs/library-hi.pdf",
      "question": "ಗ್ರಂಥಾಲಯವು ಯಾವ ದಿನ ಮುಚ್ಚಿರುತ್ತದೆ?",
      "expected": {"page_number": 4, "text": "पुस्तकालय सोमवार को बंद रहता है।"}
    },
    {
      "id": "te-01",
      "language": "te",
      "pdf": "pdfs/rainwater-ta.pdf",
      "question": "వర్షపు నీటిని ఎలా సేకరించాలి?",
      "expected": {"page_number": 2, "text": "மழைநீரைக் குழாய் வழியாகச் சேகரிப்புத் தொட்டிக்குக் கொண்டு செல்லலாம்."}
    },
    {
      "id": "ml-05",
      "language": "ml",
      "pdf": "pdfs/rainwater-ta.pdf",
      "question": "അടുത്തുള്ള ആശുപത്രിയുടെ ഫോൺ നമ്പർ എന്താണ്?",
      "expected": null
    }
  ]
}
```

An answerable question counts as a hit when a top-three passage contains the labeled excerpt on the labeled page. The evaluator normalizes Unicode to NFC and collapses whitespace before matching to account for PDF line wraps. Hit@3 divides hits by the number of answerable questions. Retrieval time comes from the API's `Server-Timing` header and covers request handling through preparation of the ranked response, including question embedding and the Chroma search. Latency summaries include answerable and unanswerable questions.

## Local smoke test

The test used a generated five-language PDF, the official BGE-M3 CPU weights, and loopback HTTP with external Python socket connections blocked. It also verified invalid and textless PDF handling, blank questions, unknown IDs, short documents, document filtering, and retrieval after a server restart. These timings describe five test questions on this machine. The shared benchmark is pending.

| Question language | Source language | Expected PDF page | Retrieved rank | Retrieval (ms) |
| --- | --- | ---: | ---: | ---: |
| Hindi | Kannada | 4 | 1 | 604 |
| Kannada | Hindi | 3 | 1 | 543 |
| Tamil | Malayalam | 6 | 1 | 501 |
| Telugu | Tamil | 2 | 1 | 571 |
| Malayalam | Telugu | 5 | 1 | 575 |

## Offline retrieval regression checks

On the saved Hindi story PDF, the Telugu question “పావురాలు దేనిలో చిక్కుకున్నాయి?” returned the supporting sentence from PDF page 9 and the Telugu answer said the pigeons were caught in a net. The saved index was reused with OCR enabled. The separate Telugu question asking for the donkey's daily water quantity still returned no citation and correctly abstained.

In the earlier ten-case regression set, the expected page appeared in all seven answerable cases. Six generated answers were fully correct. The Tamil hare question cited the correct page but received a partial grade for wording and an unsupported detail. All three unanswerable questions correctly abstained. The scanned Telugu label-width check returned 60 mm from PDF page 4.
