"""Permission precedence across account and game rules."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from open_workshop_access.contracts.state import AccessState
from open_workshop_access.permissions import PermissionPolicy, parse_rules


class PermissionPolicyTests(unittest.TestCase):
    def test_account_scope_precedes_general_for_every_resource(self):
        policy = PermissionPolicy(
            parse_rules(
                "game:edit:author=0,game:edit:any=1,modpack:delete:owner=1,modpack:delete:any=0"
            )
        )
        self.assertFalse(policy.can("game", "edit", "author"))
        self.assertTrue(policy.can("game", "edit", "any"))
        self.assertTrue(policy.can("modpack", "delete", "owner"))
        self.assertFalse(policy.can("modpack", "delete", "any"))
        self.assertFalse(policy.can("game", "create"))

    def test_personal_game_and_global_precedence(self):
        cases = [
            (
                "mod:edit:author=0,mod:edit:any=1",
                "mod:admin:game=1",
                "author",
                False,
                "account_scope",
            ),
            (
                "mod:edit:author=1,mod:edit:any=0",
                "mod:edit:game=0",
                "author",
                True,
                "account_scope",
            ),
            (
                "mod:edit:any=1",
                "mod:edit:game=0,mod:admin:game=1",
                "any",
                False,
                "game",
            ),
            ("mod:edit:any=0", "mod:admin:game=1", "any", True, "game"),
            ("mod:edit:any=1", "mod:admin:game=0", "any", False, "game"),
            ("mod:edit:any=1", "", "any", True, "account_any"),
            ("mod:edit=1", "", "any", True, "account"),
            ("", "", "any", False, "missing"),
        ]
        for account, game, scope, expected, source in cases:
            with self.subTest(account=account, game=game, scope=scope):
                decision = (
                    PermissionPolicy(parse_rules(account))
                    .for_game(game)
                    .decide("mod", "edit", scope)
                )
                self.assertEqual((decision.value, decision.source), (expected, source))

    def test_game_assignment_only_applies_to_mod_moderation(self):
        policy = PermissionPolicy({}).for_game("mod:admin:game=1")
        self.assertTrue(policy.has_game_moderation())
        self.assertTrue(policy.can("mod", "edit", "any"))
        self.assertTrue(policy.can("mod", "authors", "any"))
        self.assertTrue(policy.can("mod", "delete", "any"))
        self.assertFalse(policy.can("mod", "create"))
        self.assertFalse(policy.can("game", "edit", "any"))
        self.assertFalse(
            PermissionPolicy(parse_rules("mod:admin:game=1")).has_game_moderation()
        )

    def test_invalid_game_rules_do_not_grant_game_permissions(self):
        policy = PermissionPolicy({}).for_game("mod:admin:game=1,mod:edit:game=oops")
        self.assertFalse(policy.has_game_moderation())
        self.assertFalse(policy.can("mod", "edit", "any"))
        self.assertFalse(
            AccessState(permissions="mod:create=1,mod:create=0").can("mod", "create")
        )

    def test_account_game_scope_alone_is_not_an_assignment(self):
        policy = PermissionPolicy(parse_rules("mod:edit:game=1"))
        self.assertFalse(policy.can("mod", "edit", "game"))
        self.assertFalse(policy.has_game_moderation())

    def test_explicit_denials_override_game_moderator_role_for_visibility(self):
        policy = PermissionPolicy({}).for_game(
            "mod:admin:game=1,mod:edit:game=0,mod:authors:game=0,mod:delete:game=0"
        )
        self.assertFalse(policy.has_game_moderation())
        for action in ("edit", "authors", "delete"):
            self.assertFalse(policy.can("mod", action, "any"))
