"""Run python -m unittest test_grounding from the repository root."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from pdf_sections import page_sections, evidence_text
from retrieval_rank import BM25Index

sys.path.insert(0, str(Path(__file__).parent / "FrontEnd"))
with patch.dict(sys.modules, {"workspace": Mock()}):
    import client


class Grounding(unittest.TestCase):
    question = "పావురాలు దేనిలో చిక్కుకున్నాయి?"
    fact = "పావురాలు వలలో చిక్కుకున్నాయి."
    row = dict(text="రాజు ఇంటికి వెళ్ళాడు. " + fact, page_number=4, source_id="book:p4:c1")

    def test_wrapped_line(self):
        records, _ = page_sections("The pigeons\nwere caught in a net that the hunter had left on the ground.", 4, ("", ""))
        self.assertIn("The pigeons were caught", records[0][2])

    def test_exercise(self):
        self.assertFalse(evidence_text(self.question))
        self.assertEqual(evidence_text(self.question + " " + self.fact), self.fact)

    def test_lexical(self):
        index = BM25Index([("p2", "రాజు ఇంటికి వెళ్ళాడు."), ("p4", self.fact)])
        self.assertEqual(index.search(self.question, 1), ["p4"])

    def test_page_mismatch(self):
        for key in ["book:p3:c1", "other:p4:c1"]:
            with patch.object(client, "post", return_value=[dict(self.row, source_id=key)]):
                with self.assertRaises(client.ServiceError):
                    client.search_passages("book", self.question)

    def test_answer(self):
        with patch.object(client, "stream_answer", side_effect=[
                '{"citation_ids":["S1"],"answer":"వలలో."}', '{"support":["E2"]}']):
            answer, sources, _ = client.generate(self.question, "Telugu", [self.row])
        self.assertEqual(answer, "వలలో.")
        self.assertEqual([(s["page_number"], s["excerpt"]) for s in sources], [(4, self.fact)])

    def test_unsupported(self):
        for verdict in ['{"support":[]}', '{"support":["E9"]}', 'invalid']:
            with patch.object(client, "stream_answer", side_effect=[
                    '{"citation_ids":["S1"],"answer":"నీటిలో."}', verdict]):
                self.assertEqual(client.generate(self.question, "Telugu", [self.row])[:2],
                                 (client.MISSING["Telugu"], []))

    def test_fake_excerpt(self):
        self.assertFalse(client.verify_support(self.question, self.fact, [dict(self.row, excerpt="invented")]))

    def test_cross_language(self):
        text = "कबूतर जाल में फँस गए।"
        with patch.object(client, "stream_answer", side_effect=[
                '{"citation_ids":["S1"],"answer":"వలలో."}', '{"support":["E1"]}']):
            result = client.generate(self.question, "Telugu", [dict(self.row, text=text)])
        self.assertEqual(result[1][0]["excerpt"], text)

    def test_telugu_repetition(self):
        first = "వర్షపు నీటి సంరక్షణ భూగర్భ జలాల స్థాయిని పెంచుతుంది."
        second = "వర్షపు నీటిని నిల్వ చేయడం వల్ల భూగర్భ జలాల స్థాయి మెరుగుపడుతుంది."
        third = "వర్షపు నీటిని నిల్వ చేయడం వల్ల భూగర్భ జలాల స్థాయి పెరుగుతుంది."
        with patch.object(client, "stream_answer", return_value='{"duplicates":["A2","A3"]}'):
            self.assertEqual(client.concise_answer(" ".join([first,second,third,second])), first)

    def test_distinct_facts(self):
        text = "जल स्तर बढ़ता है। मिट्टी में नमी बढ़ती है।"
        with patch.object(client, "stream_answer", return_value='{"duplicates":[]}'):
            self.assertEqual(client.concise_answer(text), text)

    def test_distinct_numbers(self):
        text = "पहले 2.5 लीटर थे। अब 5 लीटर हैं।"
        with patch.object(client, "stream_answer", return_value='{"duplicates":["A2"]}'):
            self.assertEqual(client.concise_answer(text), text)

    def test_exact_repeat(self):
        self.assertEqual(client.concise_answer("నీరు. నీరు."), "నీరు.")


    def test_quantity_requires_amount(self):
        q = "గిన్నెలో ఎన్ని లీటర్ల నీరు ఉంది?"
        row = dict(self.row, text="గిన్నెలో కొంచెం నీరు ఉంది.")
        with patch.object(client, "stream_answer", return_value=
                '{"citation_ids":["S1"],"answer":"గిన్నెలో కొంచెం నీరు ఉంది."}') as model:
            self.assertEqual(client.generate(q, "Telugu", [row])[:2], (client.MISSING["Telugu"], []))
            self.assertEqual(model.call_count, 1)

    def test_verified_time_keeps_original_wording(self):
        q = "आम कब पके?"
        sentence = "सावन में आम पके।"
        row = dict(self.row, text=sentence)
        with patch.object(client, "stream_answer", side_effect=[
                '{"citation_ids":["S1"],"answer":"आम पके।"}', '{"support":["E1"]}']):
            answer, sources, _ = client.generate(q, "Hindi", [row])
        self.assertEqual(answer, sentence)
        self.assertEqual(sources[0]["excerpt"], sentence)
