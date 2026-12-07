import pytest

from jhp_testkit.patch import PatchError, apply_patch


def test_patch_does_not_mutate_base():
    base = {"body": {"a": 1}, "list": [1, 2]}
    out = apply_patch(base, {"body.b": 2, "body.c.d": 3, "list": [9]})
    assert out == {"body": {"a": 1, "b": 2, "c": {"d": 3}}, "list": [9]}
    assert base == {"body": {"a": 1}, "list": [1, 2]}


def test_patch_rejects_crossing_scalar():
    with pytest.raises(PatchError):
        apply_patch({"body": 1}, {"body.selRunTime": 2})


def test_patch_rejects_empty_segment():
    with pytest.raises(PatchError):
        apply_patch({}, {"body..x": 1})
    with pytest.raises(PatchError):
        apply_patch({}, {"": 1})


def test_null_intermediate_is_not_silently_replaced():
    with pytest.raises(PatchError):
        apply_patch({"body": None}, {"body.x": 1})
    with pytest.raises(PatchError):
        apply_patch({"body": {"x": None}}, {"body.x.y": 1})

