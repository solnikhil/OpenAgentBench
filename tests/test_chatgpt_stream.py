"""Regression coverage for subscription SSE terminal envelopes omitting output."""
import io
import json
import time
import unittest

from harness.agent.chatgpt import ChatGPTProvider
from harness.agent.providers import ProviderError


def done(index, item):
    return {'type': 'response.output_item.done', 'output_index': index, 'item': item}


def terminal(output, kind='response.completed'):
    return {'type': kind, 'response': {'output': output, 'usage': {'input_tokens': 10, 'output_tokens': 5}}}


def parse(*events, trailing_newline=True):
    wire = '\n\n'.join('data: ' + json.dumps(e) for e in events)
    if trailing_newline:
        wire += '\n\n'
    return ChatGPTProvider._read_stream(io.BytesIO(wire.encode()), time.monotonic() + 10)


CALL = {'type': 'function_call', 'status': 'completed', 'call_id': 'call_one',
        'name': 'get_time', 'arguments': '{}'}
TEXT = {'type': 'message', 'role': 'assistant', 'status': 'completed',
        'content': [{'type': 'output_text', 'text': 'Done.'}]}


class SubscriptionStreamTests(unittest.TestCase):
    def test_omitted_terminal_calls_are_delivered_to_agent(self):
        event = parse(done(0, CALL), terminal([]))
        provider = ChatGPTProvider('test-model', None)
        message, usage = provider.from_response(event['response'])
        self.assertEqual(message['tool_calls'][0]['function'], {'name': 'get_time', 'arguments': '{}'})
        self.assertEqual(usage['finish_reason'], 'tool_calls')

    def test_ordered_complete_items_and_no_final_newline(self):
        event = parse(done(1, TEXT), done(0, CALL), terminal([]), trailing_newline=False)
        self.assertEqual(event['response']['output'], [CALL, TEXT])

    def test_full_terminal_does_not_duplicate_items(self):
        self.assertEqual(parse(done(0, TEXT), terminal([TEXT]))['response']['output'], [TEXT])

    def test_empty_reply_without_items_remains_empty(self):
        self.assertEqual(parse(terminal([]))['response']['output'], [])

    def test_unfinished_or_missing_items_are_provider_errors(self):
        added = {'type': 'response.output_item.added', 'output_index': 0, 'item': CALL}
        for events in ((added, terminal([])), (done(1, CALL), terminal([])),
                       (done(0, CALL), done(1, TEXT), terminal([CALL]))):
            with self.subTest(events=events), self.assertRaises(ProviderError):
                parse(*events)

    def test_conflicting_duplicate_and_malformed_indices_fail_closed(self):
        changed = dict(CALL, arguments='{"changed":true}')
        with self.assertRaises(ProviderError):
            parse(done(0, CALL), done(0, changed), terminal([]))
        for index in (-1, True, '0'):
            with self.subTest(index=index), self.assertRaises(ProviderError):
                parse(done(index, CALL), terminal([]))

    def test_failed_and_incomplete_terminals_not_repaired(self):
        for kind in ('response.failed', 'response.incomplete'):
            event = parse(done(0, CALL), terminal([], kind))
            self.assertEqual(event['type'], kind)
            self.assertEqual(event['response']['output'], [])

    def test_completed_reasoning_is_replayed_without_leaking_into_message(self):
        reasoning = {'type': 'reasoning', 'encrypted_content': 'opaque', 'summary': []}
        event = parse(done(0, reasoning), done(1, CALL), terminal([]))
        provider = ChatGPTProvider('test-model', None)
        message, _ = provider.from_response(event['response'])
        self.assertNotIn('opaque', json.dumps(message))
        self.assertEqual(provider._turns[('call_one',)][0], reasoning)

    def test_duplicate_done_is_idempotent(self):
        self.assertEqual(parse(done(0, TEXT), done(0, TEXT), terminal([]))['response']['output'], [TEXT])


if __name__ == '__main__':
    unittest.main()
