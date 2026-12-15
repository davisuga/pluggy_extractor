import datetime
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import drive_export as export


class PositionsExportTests(unittest.TestCase):
    def run_positions(self, metadata, *, holdings='{"id":"fake-holding"}\n',
                      env_overrides=None, stale=False):
        with tempfile.TemporaryDirectory() as directory:
            now = int(datetime.datetime.now().timestamp())
            root = Path(directory)
            run = root / str(now - (7200 if stale else 0))
            run.mkdir()
            (run / 'accounts.jsonl').write_text('{"balance":123}\n')
            (run / 'investments.jsonl').write_text(holdings)
            (run / 'transactions.jsonl').write_text('{"id":"not-for-this-export"}\n')
            env = dict(GOOGLE_DRIVE_POSITIONS_ENABLED='true',
                       GOOGLE_DRIVE_POSITIONS_FILE_ID='fake-positions',
                       GOOGLE_DRIVE_FILE_ID='fake-legacy',
                       GOOGLE_DRIVE_CLIENT_ID='client', GOOGLE_DRIVE_CLIENT_SECRET='secret',
                       GOOGLE_DRIVE_REFRESH_TOKEN='refresh')
            env.update(env_overrides or {})
            with patch.dict(os.environ, env, clear=True), \
                 patch.object(export, 'request', side_effect=[
                     {'access_token': 'token'}, metadata, {'id': 'fake-positions'}]) as request:
                with patch.object(export, 'Path', return_value=root):
                    export.main(positions_only=True)
                return request.call_args_list

    def private_target(self, **changes):
        return dict({'id': 'fake-positions', 'mimeType': 'text/plain', 'ownedByMe': True,
                     'shared': False, 'trashed': False, 'capabilities': {'canEdit': True}},
                    **changes)

    def test_positions_only_with_legacy_off(self):
        calls = self.run_positions(self.private_target())
        url, payload, _, method = calls[-1].args
        self.assertIn('/fake-positions?', url)
        self.assertEqual(method, 'PATCH')
        self.assertIn(b'=== accounts ===\n{"balance":123}', payload)
        self.assertIn(b'=== investments ===\n{"id":"fake-holding"}', payload)
        self.assertNotIn(b'not-for-this-export', payload)
        self.assertNotIn(b'=== account_details ===', payload)

    def test_empty_holdings_are_a_valid_explicit_section(self):
        calls = self.run_positions(self.private_target(), holdings='')
        self.assertTrue(calls[-1].args[1].endswith(b'=== investments ===\n'))

    def test_shared_or_uncertain_target_never_receives_payload(self):
        for changes in ({'shared': True}, {'shared': None}, {'ownedByMe': False},
                        {'driveId': 'synthetic'}, {'trashed': True},
                        {'id': 'different-file'}, {'capabilities': {}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.run_positions(self.private_target(**changes))

    def test_malformed_stale_or_same_target_are_rejected(self):
        for kwargs in ({'holdings': 'bad json'}, {'stale': True},
                       {'env_overrides': {'GOOGLE_DRIVE_FILE_ID': 'fake-positions'}}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.run_positions(self.private_target(), **kwargs)

    def test_opt_in_does_not_contact_google_when_off(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(export, 'request') as request:
            export.main(positions_only=True)
            request.assert_not_called()
