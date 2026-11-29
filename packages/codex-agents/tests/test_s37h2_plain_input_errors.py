"""S37-N2-1: the remaining bare "input validation failed" refusals give a plain reason and a next step in fixed wording."""
import json
import time

from tests.learning_cli_support import LearningCliBase
from test_framework import requirements

WHY = 'Real command line refusals with fixed wording; no client scenario is involved.'


class PlainInputErrorTests(LearningCliBase):
    def refusal(self, command, *arguments):
        reply = self._run(command, *arguments, expected=2)
        self.assertEqual('input validation failed', reply['error'])  # The existing text and exit status stay.
        self.assertFalse(reply['ready'])
        return reply

    @requirements('S37-N2-1', why_not_scenario=WHY)
    def test_S37_N2_1_a_future_retention_time_says_why_and_what_to_do(self):
        future = str(time.time_ns() // 1_000_000 + 10 * 86_400_000)
        reply = self.refusal('learning-expire', '--now-ms', future)
        self.assertEqual('the retention time is in the future', reply['reason'])
        self.assertEqual('give a time up to now, or leave it out to use the current time', reply['next_step'])
        self.assertNotIn(future, json.dumps(reply))

    @requirements('S37-N2-1', why_not_scenario=WHY)
    def test_S37_N2_1_an_invalid_maximum_age_says_why_and_what_to_do(self):
        reply = self.refusal('learning-run-cycle', '--max-age-ms', '0')
        self.assertEqual('the maximum age is less than 1 millisecond', reply['reason'])
        self.assertEqual('give a maximum age of 1 or more milliseconds', reply['next_step'])

    @requirements('S37-N2-1', why_not_scenario=WHY)
    def test_S37_N2_1_an_unreadable_input_file_says_why_and_what_to_do(self):
        reply = self.refusal('learning-route', '--task', str(self.project / 'no-such-task.json'))
        self.assertEqual('the input file (or standard input) could not be read', reply['reason'])
        self.assertEqual('check that the path exists and can be read, then run the command again', reply['next_step'])
        self.assertNotIn('no-such-task', json.dumps(reply))

    @requirements('S37-N2-1', why_not_scenario=WHY)
    def test_S37_N2_1_a_refusal_without_fixed_wording_stays_as_before(self):
        path = self.project / 'broken.json'
        path.write_text('{"id": ')
        reply = self.refusal('learning-route', '--task', str(path))
        self.assertEqual({'ready': False, 'error': 'input validation failed'}, reply)
