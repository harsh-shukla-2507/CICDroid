"""Tests for the graph routing logic and state transitions."""

from __future__ import annotations

from src.graph import _route_after_deploy, _route_after_test


class TestRouteAfterTest:
    def test_pass(self):
        state = {"test_passed": True, "iteration": 0, "max_iterations": 5}
        assert _route_after_test(state) == "pass"

    def test_fail_with_retries_left(self):
        state = {"test_passed": False, "iteration": 2, "max_iterations": 5}
        assert _route_after_test(state) == "fail"

    def test_fail_at_max_retries(self):
        state = {"test_passed": False, "iteration": 5, "max_iterations": 5}
        assert _route_after_test(state) == "max_retries"


class TestRouteAfterDeploy:
    def test_success(self):
        state = {"deploy_success": True, "iteration": 0, "max_iterations": 5}
        assert _route_after_deploy(state) == "success"

    def test_fail_with_retries_left(self):
        state = {"deploy_success": False, "iteration": 1, "max_iterations": 5}
        assert _route_after_deploy(state) == "fail"

    def test_fail_at_max_retries(self):
        state = {"deploy_success": False, "iteration": 5, "max_iterations": 5}
        assert _route_after_deploy(state) == "max_retries"
