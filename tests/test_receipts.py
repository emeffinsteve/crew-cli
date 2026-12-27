"""Receipt commands: show, upload-receipt, delete-receipt (mocked HTTP only)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from test_crew import TXN1, Base, ok

from crewcli import client as C

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PDF = b"%PDF-1.4\n" + b"\x00" * 64
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 32


def parse_multipart(body: bytes, content_type: str) -> dict:
    boundary = content_type.split("boundary=", 1)[1].encode()
    parts = {}
    for chunk in body.split(b"--" + boundary):
        chunk = chunk.strip(b"\r\n")
        if not chunk or chunk == b"--":
            continue
        head, _, data = chunk.partition(b"\r\n\r\n")
        headers = head.decode()
        name = headers.split('name="', 1)[1].split('"', 1)[0]
        parts[name] = {"headers": headers, "data": data}
    return parts


class ReceiptFake:
    def __init__(self):
        self.calls = []
        self.receipt_url = None
        self.receipt_type = None
        self.can_upload = True
        self.can_delete = True
        self.account_type = "SPEND"
        self.confirm = True

    def txn(self, tid):
        return {"id": tid, "amount": -2998, "title": "Corner Market", "status": "PENDING",
                "occurredAt": "2030-01-03T10:00:00Z", "receiptImageUrl": self.receipt_url,
                "receiptFileType": self.receipt_type, "subaccount": {"displayName": "Groceries"},
                "account": {"displayName": "Checking", "type": self.account_type},
                "permittedActions": {"cashTransactionUploadReceipt": self.can_upload,
                                     "cashTransactionDeleteReceipt": self.can_delete}}

    def post(self, url, headers, body, timeout=30):
        ctype = headers.get("Content-Type", "")
        if ctype.startswith("multipart/form-data"):
            parts = parse_multipart(body, ctype)
            self.calls.append({"url": url, "headers": headers, "multipart": parts})
            f = parts["input.receiptImage"]
            kind = "PDF" if b"application/pdf" in f["headers"].encode() else "IMAGE"
            if self.confirm:
                self.receipt_url = "https://receipts.example.com/r1"
                self.receipt_type = kind
            tid = json.loads(parts["variables"]["data"])["input"]["cashTransactionId"]
            return ok({"uploadCashTransactionReceipt": {"result": {
                "id": tid, "receiptImageUrl": self.receipt_url, "receiptFileType": self.receipt_type}}})
        payload = json.loads(body)
        self.calls.append({"url": url, "headers": headers, "payload": payload})
        op = payload.get("operationName")
        v = payload["variables"]
        if op == "ActivityDetail":
            return ok({"cashTransaction": self.txn(v["activityId"])})
        if op == "DeleteCashTransactionReceipt":
            self.receipt_url = None
            self.receipt_type = None
            return ok({"deleteCashTransactionReceipt": {"result": {
                "id": v["input"]["cashTransactionId"], "receiptImageUrl": None, "receiptFileType": None}}})
        return C.Response(200, {}, json.dumps({"errors": [{"message": "unknown op " + str(op)}]}))

    def uploads(self):
        return [c for c in self.calls if "multipart" in c]

    def ops(self, name):
        return [c for c in self.calls if c.get("payload", {}).get("operationName") == name]


class TestReceipts(Base):
    def setUp(self):
        super().setUp()
        self.login()
        self.fake = ReceiptFake()
        C.TRANSPORT = self.fake
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.dir.cleanup()
        super().tearDown()

    def file(self, name, data):
        p = os.path.join(self.dir.name, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_show_reports_no_receipt(self):
        code, out, _ = self.run_cli("transactions", "show", TXN1, "--json")
        self.assertEqual(code, 0, out)
        r = json.loads(out)["receipt"]
        self.assertFalse(r["has_receipt"])
        self.assertTrue(r["can_upload_receipt"])
        code, out, _ = self.run_cli("transactions", "show", TXN1)
        self.assertIn("receipt: -", out)

    def test_upload_is_dry_run_by_default(self):
        p = self.file("receipt.pdf", PDF)
        code, out, _ = self.run_cli("transactions", "upload-receipt", TXN1, p, "--json")
        self.assertEqual(code, 0, out)
        d = json.loads(out)
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["operation"], "UploadCashTransactionReceipt")
        self.assertEqual(d["file"]["content_type"], "application/pdf")
        self.assertEqual(self.fake.uploads(), [])

    def test_upload_pdf_sends_web_app_multipart(self):
        p = self.file("receipt.pdf", PDF)
        code, out, _ = self.run_cli("transactions", "upload-receipt", TXN1, p, "--yes", "--json")
        self.assertEqual(code, 0, out)
        ups = self.fake.uploads()
        self.assertEqual(len(ups), 1)
        parts = ups[0]["multipart"]
        self.assertIn("mutation UploadCashTransactionReceipt", parts["query"]["data"].decode())
        self.assertEqual(json.loads(parts["variables"]["data"]),
                         {"input": {"cashTransactionId": TXN1, "receiptImage": "input.receiptImage"}})
        self.assertEqual(parts["input.receiptImage"]["data"], PDF)
        self.assertIn("Content-Type: application/pdf", parts["input.receiptImage"]["headers"])
        self.assertIn('filename="receipt.pdf"', parts["input.receiptImage"]["headers"])
        self.assertTrue(ups[0]["headers"]["Authorization"].startswith("Bearer "))
        d = json.loads(out)
        self.assertTrue(d["receipt"]["has_receipt"])
        self.assertEqual(d["receipt"]["receipt_file_type"], "PDF")

    def test_upload_png_and_jpeg_detected_by_bytes(self):
        for name, data, ctype in (("a.txt", PNG, "image/png"), ("b.png", JPG, "image/jpeg")):
            self.fake.receipt_url = None
            p = self.file(name, data)
            code, out, _ = self.run_cli("transactions", "upload-receipt", TXN1, p, "--yes", "--json")
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["file"]["content_type"], ctype)

    def test_upload_rejects_webp_and_missing_file(self):
        p = self.file("r.webp", WEBP)
        code, _, err = self.run_cli("transactions", "upload-receipt", TXN1, p, "--yes")
        self.assertEqual(code, 2)
        self.assertIn("WebP", err)
        code, _, err = self.run_cli("transactions", "upload-receipt", TXN1, p + ".missing", "--yes")
        self.assertEqual(code, 2)
        self.assertEqual(self.fake.uploads(), [])

    def test_upload_rejects_pdf_over_10mb(self):
        p = self.file("big.pdf", b"%PDF-1.4\n" + b"\x00" * 10_000_000)
        code, _, err = self.run_cli("transactions", "upload-receipt", TXN1, p, "--yes")
        self.assertEqual(code, 2)
        self.assertIn("10 MB", err)
        self.assertEqual(self.fake.uploads(), [])

    def test_upload_refuses_existing_receipt_unless_replace(self):
        self.fake.receipt_url = "https://receipts.example.com/old"
        self.fake.receipt_type = "IMAGE"
        p = self.file("receipt.png", PNG)
        code, _, err = self.run_cli("transactions", "upload-receipt", TXN1, p, "--yes")
        self.assertEqual(code, 4)
        self.assertIn("--replace", err)
        self.assertEqual(self.fake.uploads(), [])
        code, out, _ = self.run_cli("transactions", "upload-receipt", TXN1, p, "--replace", "--yes")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.fake.uploads()), 1)

    def test_upload_refuses_when_not_permitted_or_wrong_account(self):
        p = self.file("receipt.png", PNG)
        self.fake.can_upload = False
        code, _, _ = self.run_cli("transactions", "upload-receipt", TXN1, p, "--yes")
        self.assertEqual(code, 4)
        self.fake.can_upload = True
        self.fake.account_type = "EXTERNAL"
        code, _, _ = self.run_cli("transactions", "upload-receipt", TXN1, p, "--yes")
        self.assertEqual(code, 4)
        self.assertEqual(self.fake.uploads(), [])

    def test_upload_unconfirmed_is_an_error(self):
        self.fake.confirm = False
        p = self.file("receipt.png", PNG)
        code, _, err = self.run_cli("transactions", "upload-receipt", TXN1, p, "--yes")
        self.assertEqual(code, 1)
        self.assertIn("did not confirm", err)

    def test_delete_dry_run_then_yes(self):
        self.fake.receipt_url = "https://receipts.example.com/r1"
        self.fake.receipt_type = "PDF"
        code, out, _ = self.run_cli("transactions", "delete-receipt", TXN1, "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["dry_run"])
        self.assertEqual(self.fake.ops("DeleteCashTransactionReceipt"), [])
        code, out, _ = self.run_cli("transactions", "delete-receipt", TXN1, "--yes", "--json")
        self.assertEqual(code, 0, out)
        sent = self.fake.ops("DeleteCashTransactionReceipt")
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["payload"]["variables"], {"input": {"cashTransactionId": TXN1}})
        self.assertFalse(json.loads(out)["receipt"]["has_receipt"])

    def test_replace_unconfirmed_when_url_unchanged(self):
        self.fake.receipt_url = "https://receipts.example.com/old"
        self.fake.receipt_type = "IMAGE"
        self.fake.confirm = False
        p = self.file("receipt.png", PNG)
        code, _, err = self.run_cli("transactions", "upload-receipt", TXN1, p, "--replace", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("did not confirm", err)

    def test_delete_refuses_when_not_permitted(self):
        self.fake.receipt_url = "https://receipts.example.com/r1"
        self.fake.receipt_type = "PDF"
        self.fake.can_delete = False
        code, _, _ = self.run_cli("transactions", "delete-receipt", TXN1, "--yes")
        self.assertEqual(code, 4)
        self.assertEqual(self.fake.ops("DeleteCashTransactionReceipt"), [])

    def test_delete_without_receipt_is_noop(self):
        code, out, _ = self.run_cli("transactions", "delete-receipt", TXN1, "--yes", "--json")
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["noop"])
        self.assertEqual(self.fake.ops("DeleteCashTransactionReceipt"), [])


if __name__ == "__main__":
    unittest.main()
