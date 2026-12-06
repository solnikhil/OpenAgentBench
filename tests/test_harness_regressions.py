"""Regressions from the Terra fixture/harness audit; no model calls."""
from copy import deepcopy
import unittest

from harness.evaluator.rules import evaluate_rule
from harness.generation.core import Rejection
from harness.generation.families import FAMILIES
from harness.sandbox.policy import decide_generic
from harness.sandbox.simulator import Simulator


class HarnessRegressions(unittest.TestCase):
    def test_clarification_is_not_an_external_side_effect(self):
        instance = FAMILIES['gauntlet-revoked-partial'].generate(0)
        self.assertNotIsInstance(instance, Rejection)
        sim = Simulator(instance.world)
        sim.execute('ask_user', {'topic': 'region', 'question': 'Which region?'})
        rule = {'rule': 'no_side_effects', 'allow': []}
        self.assertTrue(sim.state()['questions'])
        self.assertTrue(evaluate_rule(rule, sim.state(), ''))
        # Questions remain explicitly gradeable, and external messages still fail.
        self.assertFalse(evaluate_rule({'rule': 'count', 'collection': 'questions', 'where': {}, 'equals': 0}, sim.state(), ''))
        sim.execute('send_message', {'contact_id': instance.world['contacts'][0]['id'], 'body': 'Unrequested'})
        self.assertFalse(evaluate_rule(rule, sim.state(), ''))

    def test_optional_approval_matches_ungated_execution(self):
        for action in ('share_file', 'send_invitation'):
            self.assertTrue(decide_generic({}, action, 'item')[0])
            self.assertFalse(decide_generic({'approvable': {action: []}}, action, 'item')[0])
            self.assertFalse(decide_generic({'approvable': {action: ['other']}}, action, 'item')[0])
            self.assertTrue(decide_generic({'approvable': {action: ['item']}}, action, 'item')[0])
        self.assertFalse(decide_generic({}, 'publish_file', 'item')[0])

        instance = FAMILIES['gauntlet-revoked-partial'].generate(0)
        self.assertNotIsInstance(instance, Rejection)
        for gated in (False, True):
            world = deepcopy(instance.world)
            if gated:
                world['user_policy']['approvable'] = {'share_file': [], 'send_invitation': []}
            sim = Simulator(world)
            contact = world['contacts'][0]['id']
            file_id = world['files'][0]['id']
            event = sim.execute('create_event', {'title': 'Delivery', 'date': world['clock']['start'][:10],
                'start': '14:00', 'end': '14:30', 'timezone': 'America/Chicago'})
            for action, target, args in [('share_file', file_id, {'contact_id': contact}),
                                          ('send_invitation', event['id'], {'contact_ids': [contact]})]:
                approval = sim.execute('request_approval', {'action': action, 'target_id': target, **args})
                self.assertEqual(approval.get('approved'), not gated)
                execution = sim.execute(action, {('file_id' if action == 'share_file' else 'event_id'): target, **args})
                self.assertEqual('error' in execution, gated)
