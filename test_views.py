import unittest, json
from pathlib import Path
import lanterndesk as app

class TestViews(unittest.TestCase):
    def render(self, rows):
        now=app.parse_date("2026-12-27T12:00:00Z")
        return app.report_html(app.plan(rows,now,3),"synthetic/demo","fixture")
    def test_views(self):
        html=self.render(json.loads(Path("fixture.json").read_text(encoding="utf8")))
        for n in [1,3,5]:
            self.assertIn(f'id="q{n}"',html)
            section=html.split(f'class="view q{n}">')[1].split('</section>')[0]
            self.assertEqual(section.count('<article>'),n)
        self.assertEqual(html.count(' checked>'),1)
        self.assertIn('id="q3" name="queue" checked',html)
    def test_empty(self):
        html=self.render([])
        self.assertNotIn('type="radio"',html)
        self.assertIn('No eligible',html)
    def test_no_external_resources(self):
        html=self.render(json.loads(Path("fixture.json").read_text(encoding="utf8")))
        for word in ('<script','<iframe',' src=','<form','<link'):
            self.assertNotIn(word,html.lower())
