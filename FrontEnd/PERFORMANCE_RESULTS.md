# Performance results

**Local retrieval run, December 14, 2026.** The evaluator ran 15 labeled questions against the fictional [equipment fixture](number-playback-fixture.pdf) using the local FastAPI backend, BGE-M3, and ChromaDB. Each language contributed three answerable questions. A Hit@3 requires the expected page and labeled passage text among the retrieved results.

The shared 25-question benchmark is pending. This run measures retrieval. Answer accuracy, Precision@3, and Recall@3 are not yet measured. The backend does not expose a calibrated confidence score or return cosine similarity in its response.

## By question language

| Question language | Answerable | Hits | Hit@3 | Mean retrieval (ms) | Median retrieval (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hindi | 3 | 3 | 100.0% | 156.4 | 156.2 |
| Kannada | 3 | 3 | 100.0% | 159.0 | 162.5 |
| Tamil | 3 | 3 | 100.0% | 150.0 | 149.7 |
| Telugu | 3 | 3 | 100.0% | 147.3 | 146.6 |
| Malayalam | 3 | 3 | 100.0% | 152.4 | 155.5 |
| Overall | 15 | 15 | 100.0% | 153.0 | 155.5 |

Retrieval time comes from the API’s `Server-Timing` header and includes encoding the question and querying the index.

## Question-level results

| Case | Question | Expected page | Retrieved pages (rank order) | Hit@3 | Retrieval (ms) |
| --- | --- | ---: | --- | --- | ---: |
| hi-1 | चार्ज होने में कितने मिनट लगते हैं? एक छोटे वाक्य में जवाब दें और संख्या अंकों में लिखें। | 1 | 1, 2, 5 | Hit | 156.2 |
| hi-2 | मेमोरी में कितनी रीडिंग रखी जा सकती हैं? एक छोटे वाक्य में जवाब दें और संख्या अंकों में लिखें। | 1 | 1, 2, 3 | Hit | 162.8 |
| hi-3 | सेंसर का वोल्टेज कितना है? एक छोटे वाक्य में जवाब दें और संख्या अंकों में लिखें। | 1 | 1, 4, 2 | Hit | 150.4 |
| kn-1 | ಪೂರ್ಣ ಚಾರ್ಜ್ ಆಗಲು ಎಷ್ಟು ನಿಮಿಷ ಬೇಕು? ಒಂದು ಚಿಕ್ಕ ವಾಕ್ಯದಲ್ಲಿ ಉತ್ತರಿಸಿ ಮತ್ತು ಸಂಖ್ಯೆಯನ್ನು ಅಂಕೆಗಳಲ್ಲಿ ಬರೆಯಿರಿ. | 2 | 2, 1, 5 | Hit | 162.5 |
| kn-2 | ಟ್ರೇನಲ್ಲಿ ಎಷ್ಟು ಲೇಬಲ್‌ಗಳನ್ನು ಇಡಬಹುದು? ಒಂದು ಚಿಕ್ಕ ವಾಕ್ಯದಲ್ಲಿ ಉತ್ತರಿಸಿ ಮತ್ತು ಸಂಖ್ಯೆಯನ್ನು ಅಂಕೆಗಳಲ್ಲಿ ಬರೆಯಿರಿ. | 2 | 2, 4, 3 | Hit | 169.8 |
| kn-3 | ಸ್ಕ್ಯಾನ್ ಅಂತರ ಎಷ್ಟು ಸೆಂಟಿಮೀಟರ್? ಒಂದು ಚಿಕ್ಕ ವಾಕ್ಯದಲ್ಲಿ ಉತ್ತರಿಸಿ ಮತ್ತು ಸಂಖ್ಯೆಯನ್ನು ಅಂಕೆಗಳಲ್ಲಿ ಬರೆಯಿರಿ. | 2 | 2, 4, 5 | Hit | 144.7 |
| ta-1 | ஊட்டியில் எத்தனை தாள்களை வைக்கலாம்? ஒரு சிறிய வாக்கியத்தில் பதிலளித்து எண்ணை இலக்கங்களில் எழுதவும். | 3 | 3, 4, 2 | Hit | 149.7 |
| ta-2 | ஒரு கோப்பில் எத்தனை பக்கங்களைச் சேமிக்கலாம்? ஒரு சிறிய வாக்கியத்தில் பதிலளித்து எண்ணை இலக்கங்களில் எழுதவும். | 3 | 3, 4, 1 | Hit | 141.4 |
| ta-3 | காகிதத்தின் அதிகபட்ச தடிமன் எத்தனை மில்லிமீட்டர்? ஒரு சிறிய வாக்கியத்தில் பதிலளித்து எண்ணை இலக்கங்களில் எழுதவும். | 3 | 3, 4, 5 | Hit | 158.9 |
| te-1 | లేబుల్ గరిష్ఠ వెడల్పు ఎంత? ఒక చిన్న వాక్యంలో సమాధానం ఇచ్చి సంఖ్యను అంకెల్లో రాయండి. | 4 | 4, 2, 3 | Hit | 146.6 |
| te-2 | ట్రేలో ఎన్ని కాగితాలు పెట్టవచ్చు? ఒక చిన్న వాక్యంలో సమాధానం ఇచ్చి సంఖ్యను అంకెల్లో రాయండి. | 4 | 4, 2, 3 | Hit | 156.6 |
| te-3 | పరికరం బరువు ఎంత? ఒక చిన్న వాక్యంలో సమాధానం ఇచ్చి సంఖ్యను అంకెల్లో రాయండి. | 4 | 4, 5, 1 | Hit | 138.7 |
| ml-1 | പൂർത്തിയാകാൻ എത്ര സെക്കൻഡ് വേണം? ഒരു ചെറിയ വാക്യത്തിൽ ഉത്തരം നൽകി സംഖ്യ അക്കങ്ങളിൽ എഴുതുക. | 5 | 2, 1, 5 | Hit | 155.5 |
| ml-2 | ഒഴിഞ്ഞ പാത്രത്തിന്റെ ഭാരം എത്രയാണ്? ഒരു ചെറിയ വാക്യത്തിൽ ഉത്തരം നൽകി സംഖ്യ അക്കങ്ങളിൽ എഴുതുക. | 5 | 5, 4, 2 | Hit | 156.8 |
| ml-3 | ടാങ്കിന്റെ ശേഷി എത്ര ലിറ്ററാണ്? ഒരു ചെറിയ വാക്യത്തിൽ ഉത്തരം നൽകി സംഖ്യ അക്കങ്ങളിൽ എഴുതുക. | 5 | 5, 2, 4 | Hit | 145.0 |

The [raw results](retrieval-smoke.json) are loaded by the Streamlit Performance tab. The separate [Read aloud test results](READ_ALOUD_TEST_RESULTS.md) cover listening and number playback.
