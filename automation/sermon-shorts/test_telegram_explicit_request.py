import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from review_preparation import explicit_telegram_request, identity


class ExplicitRequestTests(unittest.TestCase):
    def test_request_identity_missing_invalid_and_symlink(self):
        item = {'state':'ready', 'id':'a'*32, 'projectId':'b'*32,
                'preparationId':'c'*32, 'title':'Saved title'}
        with tempfile.TemporaryDirectory() as folder, patch('queue_worker.QUEUE', Path(folder)):
            job = Path(folder) / item['id']
            job.mkdir()
            marker = job / 'telegram-review-request.json'
            self.assertFalse(explicit_telegram_request(item))
            marker.write_text(json.dumps(identity(item)))
            self.assertTrue(explicit_telegram_request(item))
            self.assertFalse(explicit_telegram_request(dict(item, preparationId='d'*32)))
            for value in ['null', '{}', '{"id":"a","id":"b"}', 'x'*1100]:
                marker.write_text(value)
                self.assertFalse(explicit_telegram_request(item))
            target = job/'other.json'
            target.write_text(json.dumps(identity(item)))
            marker.unlink()
            marker.symlink_to(target)
            self.assertFalse(explicit_telegram_request(item))


if __name__ == '__main__':
    unittest.main()
