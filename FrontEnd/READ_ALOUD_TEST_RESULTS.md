# Read aloud number tests

**Result.** All 15 written numbers and citations matched the PDF. The speech model received the expected number words in all 15 cases, and all 15 recordings passed the project owner's listening check.

Tested on December 14, 2026 in Streamlit with local retrieval, Sarvam, and Indic Parler-TTS on the RTX 4050. Each language has two whole-number cases and one decimal case. Playback was set to **0.85×**.

To reproduce the tests, upload the [fictional equipment PDF](number-playback-fixture.pdf) in **Indexed PDF** mode. Ask the questions below, verify the number and page in **View source**, then select **0.85×** and click **Read aloud**.

Offline transcription matched the expected text in 3 of 15 clips. That strict text comparison missed valid spoken forms, including Tamil `1.25` transcribed as `ஒன்று புள்ளி 25`. The listening column records the human check.

## Hindi

| Expected | Question | Written answer | Text sent to Read aloud | Cited page | Listening |
| --- | --- | --- | --- | --- | --- |
| 12 minutes | चार्ज होने में कितने मिनट लगते हैं? एक छोटे वाक्य में जवाब दें और संख्या अंकों में लिखें। | 12 मिनट | बारह मिनट | 1 | Pass |
| 48 readings | मेमोरी में कितनी रीडिंग रखी जा सकती हैं? एक छोटे वाक्य में जवाब दें और संख्या अंकों में लिखें। | मेमोरी में 48 रीडिंग रखी जा सकती हैं। | मेमोरी में अड़तालीस रीडिंग रखी जा सकती हैं। | 1 | Pass |
| 2.75 volts | सेंसर का वोल्टेज कितना है? एक छोटे वाक्य में जवाब दें और संख्या अंकों में लिखें। | सेंसर का वोल्टेज 2.75 वोल्ट है। | सेंसर का वोल्टेज दो दशमलव पचहत्तर वोल्ट है। | 1 | Pass |

## Kannada

| Expected | Question | Written answer | Text sent to Read aloud | Cited page | Listening |
| --- | --- | --- | --- | --- | --- |
| 90 minutes | ಪೂರ್ಣ ಚಾರ್ಜ್ ಆಗಲು ಎಷ್ಟು ನಿಮಿಷ ಬೇಕು? ಒಂದು ಚಿಕ್ಕ ವಾಕ್ಯದಲ್ಲಿ ಉತ್ತರಿಸಿ ಮತ್ತು ಸಂಖ್ಯೆಯನ್ನು ಅಂಕೆಗಳಲ್ಲಿ ಬರೆಯಿರಿ. | ಪೂರ್ಣ ಚಾರ್ಜ್ ಆಗಲು 90 ನಿಮಿಷ ಬೇಕು. | ಪೂರ್ಣ ಚಾರ್ಜ್ ಆಗಲು ತೊಂಬತ್ತು ನಿಮಿಷ ಬೇಕು. | 2 | Pass |
| 300 labels | ಟ್ರೇನಲ್ಲಿ ಎಷ್ಟು ಲೇಬಲ್‌ಗಳನ್ನು ಇಡಬಹುದು? ಒಂದು ಚಿಕ್ಕ ವಾಕ್ಯದಲ್ಲಿ ಉತ್ತರಿಸಿ ಮತ್ತು ಸಂಖ್ಯೆಯನ್ನು ಅಂಕೆಗಳಲ್ಲಿ ಬರೆಯಿರಿ. | ಟ್ರೇನಲ್ಲಿ 300 ಲೇಬಲ್‌ಗಳನ್ನು ಇಡಬಹುದು. | ಟ್ರೇನಲ್ಲಿ ಮುನ್ನೂರು ಲೇಬಲ್‌ಗಳನ್ನು ಇಡಬಹುದು. | 2 | Pass |
| 6.05 cm | ಸ್ಕ್ಯಾನ್ ಅಂತರ ಎಷ್ಟು ಸೆಂಟಿಮೀಟರ್? ಒಂದು ಚಿಕ್ಕ ವಾಕ್ಯದಲ್ಲಿ ಉತ್ತರಿಸಿ ಮತ್ತು ಸಂಖ್ಯೆಯನ್ನು ಅಂಕೆಗಳಲ್ಲಿ ಬರೆಯಿರಿ. | ಸ್ಕ್ಯಾನ್ ಅಂತರ 6.05 ಸೆಂ.ಮೀ ಇದೆ. | ಸ್ಕ್ಯಾನ್ ಅಂತರ ಆರು ಬಿಂದು ಸೊನ್ನೆ ಐದು ಸೆಂ.ಮೀ ಇದೆ. | 2 | Pass |

## Tamil

| Expected | Question | Written answer | Text sent to Read aloud | Cited page | Listening |
| --- | --- | --- | --- | --- | --- |
| 25 sheets | ஊட்டியில் எத்தனை தாள்களை வைக்கலாம்? ஒரு சிறிய வாக்கியத்தில் பதிலளித்து எண்ணை இலக்கங்களில் எழுதவும். | ஊட்டியில் 25 தாள்களை வைக்கலாம். | ஊட்டியில் இருபத்து ஐந்து தாள்களை வைக்கலாம். | 3 | Pass |
| 125 pages | ஒரு கோப்பில் எத்தனை பக்கங்களைச் சேமிக்கலாம்? ஒரு சிறிய வாக்கியத்தில் பதிலளித்து எண்ணை இலக்கங்களில் எழுதவும். | ஒரு கோப்பில் 125 பக்கங்களைச் சேமிக்கலாம். | ஒரு கோப்பில் நூற்று இருபத்து ஐந்து பக்கங்களைச் சேமிக்கலாம். | 3 | Pass |
| 1.25 mm | காகிதத்தின் அதிகபட்ச தடிமன் எத்தனை மில்லிமீட்டர்? ஒரு சிறிய வாக்கியத்தில் பதிலளித்து எண்ணை இலக்கங்களில் எழுதவும். | 1.25 மில்லிமீட்டர் | ஒன்று புள்ளி இருபத்து ஐந்து மில்லிமீட்டர் | 3 | Pass |

## Telugu

| Expected | Question | Written answer | Text sent to Read aloud | Cited page | Listening |
| --- | --- | --- | --- | --- | --- |
| 60 mm | లేబుల్ గరిష్ఠ వెడల్పు ఎంత? ఒక చిన్న వాక్యంలో సమాధానం ఇచ్చి సంఖ్యను అంకెల్లో రాయండి. | లేబుల్ గరిష్ఠ వెడల్పు 60 మిల్లీమీటర్లు. | లేబుల్ గరిష్ఠ వెడల్పు అరవై మిల్లీమీటర్లు. | 4 | Pass |
| 200 sheets | ట్రేలో ఎన్ని కాగితాలు పెట్టవచ్చు? ఒక చిన్న వాక్యంలో సమాధానం ఇచ్చి సంఖ్యను అంకెల్లో రాయండి. | ట్రేలో పెట్టగలిగే కాగితాల సంఖ్య 200. | ట్రేలో పెట్టగలిగే కాగితాల సంఖ్య రెండు వందలు. | 4 | Pass |
| 3.05 kg | పరికరం బరువు ఎంత? ఒక చిన్న వాక్యంలో సమాధానం ఇచ్చి సంఖ్యను అంకెల్లో రాయండి. | పరికరం బరువు 3.05 కిలోగ్రాములు. | పరికరం బరువు మూడు చుక్క సున్నా ఐదు కిలోగ్రాములు. | 4 | Pass |

## Malayalam

| Expected | Question | Written answer | Text sent to Read aloud | Cited page | Listening |
| --- | --- | --- | --- | --- | --- |
| 45 seconds | പൂർത്തിയാകാൻ എത്ര സെക്കൻഡ് വേണം? ഒരു ചെറിയ വാക്യത്തിൽ ഉത്തരം നൽകി സംഖ്യ അക്കങ്ങളിൽ എഴുതുക. | പൂർത്തിയാക്കാൻ 45 സെക്കൻഡ് വേണം. | പൂർത്തിയാക്കാൻ നാല്പത്തിയഞ്ച് സെക്കൻഡ് വേണം. | 5 | Pass |
| 180 grams | ഒഴിഞ്ഞ പാത്രത്തിന്റെ ഭാരം എത്രയാണ്? ഒരു ചെറിയ വാക്യത്തിൽ ഉത്തരം നൽകി സംഖ്യ അക്കങ്ങളിൽ എഴുതുക. | ഒഴിഞ്ഞ പാത്രത്തിന്റെ ഭാരം 180 ഗ്രാം ആണ്. | ഒഴിഞ്ഞ പാത്രത്തിന്റെ ഭാരം നൂറ്റി എൺപത് ഗ്രാം ആണ്. | 5 | Pass |
| 7.5 liters | ടാങ്കിന്റെ ശേഷി എത്ര ലിറ്ററാണ്? ഒരു ചെറിയ വാക്യത്തിൽ ഉത്തരം നൽകി സംഖ്യ അക്കങ്ങളിൽ എഴുതുക. | ടാങ്കിന്റെ ശേഷി 7.5 ലിറ്ററാണ്. | ടാങ്കിന്റെ ശേഷി ഏഴ് ദശാംശം അഞ്ച് ലിറ്ററാണ്. | 5 | Pass |
