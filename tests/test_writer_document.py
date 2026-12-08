# SPDX-License-Identifier: Apache-2.0
import unittest

from loopbridge.writer import OFFICE, TEXT, document_text


class WriterDocument(unittest.TestCase):
    def test_saved_plain_odf_represents_spaces_and_paragraph_breaks(self):
        start = (f'<office:document xmlns:office="{OFFICE}" xmlns:text="{TEXT}">'
                 '<office:body><office:text>')
        end = '</office:text></office:body></office:document>'
        body = '<text:p>First<text:s text:c="2"/>line.<text:line-break/>Still here.</text:p><text:p>Second line.</text:p>'
        self.assertEqual(document_text((start + body + end).encode()), 'First  line.\nStill here.\nSecond line.')
        with self.assertRaises(ValueError):
            document_text((start + body.replace('c="2"', 'c="1601"') + end).encode())
        with self.assertRaises(ValueError):
            document_text((start + body.replace('text:s text:c="2"', 'text:tab') + end).encode())
        with self.assertRaises(ValueError):
            document_text((start + body.replace('text:line-break', 'text:line-break text:c="2"') + end).encode())

    def test_seed_requires_plain_flat_odf(self):
        start = (f'<office:document xmlns:office="{OFFICE}" xmlns:text="{TEXT}" '
                 'office:mimetype="application/vnd.oasis.opendocument.text">')
        body = '<office:body><office:text><text:p>Original.</text:p></office:text></office:body>'
        end = '</office:document>'
        self.assertEqual(document_text((start + body + end).encode(), seed=True), 'Original.')
        for extra in ('<office:scripts/>', '<?other instructions?>'):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                document_text((start + extra + body + end).encode(), seed=True)
        with self.assertRaises(ValueError):
            document_text((start + body.replace('<text:p>', '<text:p text:style-name="style">') + end).encode(),
                          seed=True)
