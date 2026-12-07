# SPDX-License-Identifier: Apache-2.0
import unittest

from loopbridge.writer import OFFICE, TEXT, document_text


class WriterDocument(unittest.TestCase):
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
