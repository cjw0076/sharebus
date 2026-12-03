import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from store import BusError, BusStore


class DirectPromptTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = BusStore(directory.name)
        self.sender = self.store.register("codex")[0]["id"]
        self.target = self.store.register("claude", mode="managed_new")[0]["id"]
        self.unrelated = self.store.register("claude", mode="managed_new")[0]["id"]

    def test_concurrent_retries_and_exact_result(self):
        self.store.set_agent_roots(True)
        prompt = (self.sender, self.target, "서로 다른\n두 줄", "request.1")
        with ThreadPoolExecutor(max_workers=5) as pool:
            receipts = list(pool.map(lambda _: self.store.direct_prompt(*prompt), range(5)))
        receipt = receipts[0]
        self.assertTrue(all(item == receipt for item in receipts))
        self.assertEqual(receipt["state"], "queued")
        self.assertIsNone(receipt["result"])
        self.assertIsNone(self.store.claim(self.unrelated))
        job = self.store.claim(self.target)
        self.assertEqual(job["event"]["body"], prompt[2])
        self.assertEqual(job["event"]["id"], receipt["event_id"])
        self.store.await_native(job["id"], "Input was accepted")
        self.assertIsNone(self.store.prompt_receipt(self.sender, job["id"])["result"])
        self.store.finish(job["id"], "completed", text="응답\n완료")
        self.store.set_paused(True)
        self.store.set_agent_roots(False)
        final = self.store.direct_prompt(*prompt)
        self.assertEqual(final["state"], "completed")
        self.assertEqual(final["result"], "응답\n완료")
        self.assertEqual(len(self.store.jobs()), 1)
        for viewer in ("user", self.sender, self.target):
            self.assertEqual(self.store.prompt_receipt(viewer, job["id"]), final)
        with self.assertRaises(BusError):
            self.store.prompt_receipt(self.unrelated, job["id"])
        for recipient, body in ((self.unrelated, prompt[2]), (self.target, "updated")):
            with self.assertRaises(BusError) as denied:
                self.store.direct_prompt(self.sender, recipient, body, prompt[3])
            self.assertEqual(denied.exception.status, 409)

    def test_control_root_authority_and_budget(self):
        self.assertFalse(self.store.agent_roots_enabled())
        with self.assertRaises(BusError):
            self.store.direct_prompt(self.sender, self.target, "rootless", "a")
        with self.assertRaises(BusError):
            self.store.set_agent_roots("true")
        root = self.store.send("user", self.sender, "one turn only", "task", budget=1)
        self.store.claim(self.sender)
        receipt = self.store.direct_prompt(self.sender, self.target, "follow up", "b")
        self.assertEqual(receipt["root_id"], root["root_id"])
        self.assertIsNone(self.store.claim(self.target))
        self.assertEqual(self.store.prompt_receipt(self.sender, receipt["job_id"])["state"], "needs_human")
        self.store.update_agent(self.sender, state="paused")
        with self.assertRaises(BusError):
            self.store.direct_prompt(self.sender, self.target, "while paused", "c")

    def test_registration_routes_and_control(self):
        self.store.set_agent_roots(True)
        external = self.store.register("claude", mode="external_attached")[0]["id"]
        hosted = self.store.register("codex", mode="managed_new", native_address="avalokita-hosted/1:x")[0]["id"]
        unattested = self.store.register("codex", mode="native_attached", native_session_id="c-sid")[0]["id"]
        unknown_provider = self.store.register("other", mode="managed")[0]["id"]
        for target in ("all", "user", "claude", self.sender, external, hosted, unattested, unknown_provider):
            with self.subTest(target=target), self.assertRaises(BusError):
                self.store.direct_prompt(self.sender, target, "check", "key")
        with self.assertRaises(BusError):
            self.store.direct_prompt(hosted, self.target, "bypass", "key")
        for frozen in ("paused", "needs_human", "waiting_for_user", "stopped"):
            self.store.update_agent(self.target, state=frozen)
            with self.subTest(state=frozen), self.assertRaises(BusError):
                self.store.direct_prompt("user", self.target, "check", "key")
        self.assertFalse(self.store.jobs())
        self.store.update_agent(self.target, state="idle")
        self.store.set_paused(True)
        with self.assertRaises(BusError):
            self.store.direct_prompt("user", self.target, "check", "key")

    def test_managed_question_concurrent_human_answers(self):
        question = self.store.send(self.target, "user", "Which color?", "question")["event"]["id"]
        with self.assertRaises(BusError):
            self.store.send("user", self.unrelated, "red", "answer", in_reply_to=question)
        def answer(_):
            return self.store.send("user", self.target, "red", "answer", in_reply_to=question)
        with ThreadPoolExecutor(max_workers=3) as pool:
            first, second, third = pool.map(answer, range(3))
        self.assertEqual(first, second)
        self.assertEqual(first, third)
        self.assertEqual(len(self.store.jobs()), 1)
        with self.assertRaises(BusError) as conflict:
            self.store.send("user", self.target, "green", "answer", in_reply_to=question)
        self.assertEqual(conflict.exception.status, 409)
        self.store.set_paused(True)
        self.assertEqual(answer(None)["event"]["id"], first["event"]["id"])

    def test_native_continuations_keep_original_receipt(self):
        self.store.set_agent_roots(True)
        peer = self.store.register("antigravity", mode="native_attached", native_session_id="native-sid")[0]["id"]
        receipt = self.store.direct_prompt(self.sender, peer, "Clarify and write", "initial")
        job_id = receipt["job_id"]
        for _ in range(2):
            current = self.store.claim(peer)
            self.store.await_native(current["id"], "Delivered")
            question = self.store.send(peer, "user", "Need a detail", "question")["event"]["id"]
            self.assertEqual(self.store.prompt_receipt(self.sender, job_id)["state"], "waiting_user")
            continuation = self.store.send("user", peer, "Here it is", "answer", in_reply_to=question)
            self.assertEqual(continuation["event"]["metadata"]["direct_prompt_sender"], self.sender)
            self.assertEqual(self.store.prompt_receipt(self.sender, job_id)["state"], "queued")
        final = self.store.claim(peer)
        self.store.await_native(final["id"], "Delivered")
        self.store.native_result(peer, "native-sid", "Final exact answer", final["id"], final["event_id"])
        expected = dict(receipt, state="completed", result="Final exact answer")
        self.assertEqual(self.store.prompt_receipt(self.sender, job_id), expected)
        self.assertEqual(self.store.direct_prompt(self.sender, peer, "Clarify and write", "initial"), expected)

    def test_managed_question_turn_cannot_complete_the_original_request(self):
        self.store.set_agent_roots(True)
        for timing in ("before_answer", "during_continuation"):
            with self.subTest(timing=timing):
                receipt = self.store.direct_prompt(self.sender, self.target, "Clarify then answer", timing)
                job_id = receipt["job_id"]
                self.store.claim(self.target)
                question = self.store.send(self.target, "user", "Which detail?", "question")["event"]
                self.assertEqual(question["metadata"]["waiting_job_id"], job_id)
                if timing == "before_answer":
                    self.store.finish(job_id, "completed", text="Waiting for answer")
                waiting = self.store.prompt_receipt(self.sender, job_id)
                self.assertEqual((waiting["state"], waiting["result"]), ("waiting_user", None))
                self.store.send("user", self.target, "Go ahead", "answer", in_reply_to=question["id"])
                continuation = self.store.claim(self.target)
                if timing == "during_continuation":
                    self.store.finish(job_id, "completed", text="Waiting for answer")
                self.assertEqual(self.store.prompt_receipt(self.sender, job_id)["state"], "running")
                self.store.finish(continuation["id"], "completed", text="Real completed answer")
                self.assertEqual(self.store.prompt_receipt(self.sender, job_id),
                                 dict(receipt, state="completed", result="Real completed answer"))

    def test_blank_native_continuation_preserves_correlation_without_claiming_completion(self):
        for text in ("", "\n \t"):
            with self.subTest(text=text):
                sid = "sid-" + str(len(text))
                peer = self.store.register("antigravity", mode="native_attached", native_session_id=sid)[0]["id"]
                original = self.store.direct_prompt("user", peer, "Prepare an answer", sid)
                self.store.claim(peer)
                question = self.store.send(peer, "user", "Which color?", "question")
                self.store.send("user", peer, "Blue", "answer", in_reply_to=question["event"]["id"])
                current = self.store.claim(peer)
                self.store.await_native(current["id"], "accepted")
                with self.assertRaises(BusError):
                    self.store.native_result(peer, sid, text, current["id"], "wrong event")
                response = self.store.native_result(peer, sid, text, current["id"], current["event_id"])
                self.assertFalse(response["completed"])
                self.assertTrue(response["needs_human"])
                receipt = self.store.prompt_receipt("user", original["job_id"])
                self.assertEqual(receipt["state"], "needs_human")
                self.assertIsNone(receipt["result"])
                self.assertIn("without a final answer", receipt["error"])
                self.assertFalse(self.store.agent(peer)["channel_verified"])

    def test_legacy_native_empty_result_rejected_and_whitespace_unchanged(self):
        peer = self.store.register("antigravity", mode="native_attached", native_session_id="legacy")[0]["id"]
        self.store.send("user", peer, "legacy job", "task")
        job = self.store.claim(peer)
        self.store.await_native(job["id"], "accepted")
        with self.assertRaises(BusError):
            self.store.native_result(peer, "legacy", "", job["id"], job["event_id"])
        response = self.store.native_result(peer, "legacy", "  ", job["id"], job["event_id"])
        self.assertTrue(response["completed"])

    def test_recovery_preserves_uncertain_result_and_request_key(self):
        self.store.set_agent_roots(True)
        prompt = (self.sender, self.target, "work", "recover-me")
        receipt = self.store.direct_prompt(*prompt)
        self.store.claim(self.target)
        reopened = BusStore(self.store.workspace)
        self.assertEqual(reopened.recover(), 1)
        recovered = reopened.direct_prompt(*prompt)
        self.assertEqual(recovered["job_id"], receipt["job_id"])
        self.assertEqual(recovered["state"], "needs_human")
        self.assertIn("unknown", recovered["error"])
        self.assertIsNone(reopened.claim(self.target))
        self.assertEqual(len(reopened.jobs()), 1)
