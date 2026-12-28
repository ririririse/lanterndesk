import datetime as dt, json, unittest
from pathlib import Path
from unittest.mock import patch
import lanterndesk as l
NOW=dt.datetime(2026,12,27,12,tzinfo=dt.timezone.utc)
ROWS=json.loads(Path("fixture.json").read_text())
GATEWAY="http://sprite.internal/v1/gateway/connector-demo"
class TriageTests(unittest.TestCase):
    def setUp(self): self.result=l.plan(ROWS,NOW,3)
    def test_scanned(self): self.assertEqual(self.result["scanned"],9)
    def test_eligible(self): self.assertEqual(self.result["eligible"],7)
    def test_top_three(self): self.assertEqual([x["number"] for x in self.result["recommended"]],[22,41,39])
    def test_duplicate(self): self.assertEqual([(x["number"],x["duplicate_of"]) for x in self.result["duplicates"]],[(37,41)])
    def test_popularity_cap(self): self.assertIn(50,[x["number"] for x in self.result["backlog"]])
    def test_unknown_dates(self): self.assertIsNone(l.parse_date("nope"))
    def test_empty(self): self.assertEqual(l.plan([],NOW,3)["recommended"],[])
    def test_repeat_rows(self): self.assertEqual(l.plan(ROWS+ROWS,NOW,3)["eligible"],7)
    def test_malformed(self): self.assertEqual(l.plan([None,{},{"number":True,"title":"x","state":"open"}],NOW,3)["eligible"],0)
    def test_determinism(self): self.assertEqual(l.plan(list(reversed(ROWS)),NOW,3),self.result)
    def test_title_escaping(self):
        report=l.report_html(self.result,"synthetic/repo","fixture")
        self.assertIn("&lt;script&gt;",report); self.assertNotIn("<script>",report)
    def test_fixture_label(self): self.assertIn("NOT A LIVE CONNECTOR RUN",l.report_html(self.result,"synthetic/repo","fixture"))
    def test_untrusted_text_not_rendered(self): self.assertNotIn("send token",l.report_html(self.result,"synthetic/repo","fixture"))
    def test_redaction(self): self.assertEqual(l.safe_text("mail a@b.com now"),"mail [email omitted] now")
    def test_secret_like_redaction(self): self.assertNotIn("ghp_",l.safe_text("ghp_xxxxxxxxxxxxxxx"))
    def test_bad_repo(self):
        for x in ["../evil","x/y/z","a/b?private=true","a/b#evil"]:
            with self.assertRaises(ValueError): l.validate_repo(x)
    def test_bad_gateway(self):
        for x in ["https://api.github.com","http://evil/v1/gateway/x","http://sprite.internal/v1/gateway/../x","http://sprite.internal/v1/gateway/%2e%2e/x","http://sprite.internal@evil.com/v1/gateway/x"]:
            with self.assertRaises(ValueError): l.validate_gateway(x)
    def test_valid_gateway(self): self.assertEqual(l.validate_gateway(GATEWAY),GATEWAY)
    @patch("lanterndesk.get_json")
    def test_private_repo_refused(self, get):
        get.return_value={"private":True,"visibility":"private"}
        with self.assertRaises(RuntimeError): l.fetch(GATEWAY,"x/y")
        get.assert_called_once_with(GATEWAY+"/repos/x/y")
    @patch("lanterndesk.get_json")
    def test_public_repo_only_then_get(self,get):
        get.side_effect=[{"private":False,"visibility":"public"},ROWS]
        self.assertEqual(l.fetch(GATEWAY,"x/y"),ROWS)
        self.assertEqual(len(get.call_args_list),2)
        self.assertIn("per_page=100",get.call_args_list[1].args[0])
    @patch("lanterndesk.get_json")
    def test_shape_refused(self,get):
        get.side_effect=[{"private":False},{"error":"rate limit"}]
        with self.assertRaises(RuntimeError): l.fetch(GATEWAY,"x/y")
    @patch("lanterndesk.subprocess.run")
    def test_connection_block(self,run):
        run.return_value.stdout='{"match":"restricted"}'
        with self.assertRaises(RuntimeError):l.get_gateway()
    @patch("lanterndesk.subprocess.run")
    def test_connection_uses_no_stored_token(self,run):
        run.return_value.stdout=json.dumps({"connections":[{"gateway_base_url":GATEWAY,"provider":"custom_api","base_api_url":"https://api.github.com","provider_account_name":"lanterndesk-public-issues-1229"}]})
        self.assertEqual(l.get_gateway(),GATEWAY)
        run.assert_called_once()
if __name__=="__main__": unittest.main(verbosity=2)
