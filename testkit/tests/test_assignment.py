from jhp_testkit.assignment import anonymous_hash, assignment_for


def test_assignment_is_stable():
    assert assignment_for("tester-1", "exp-selruntime") == assignment_for(
        "tester-1", "exp-selruntime"
    )


def test_assignment_is_roughly_balanced():
    values = [assignment_for(f"tester-{i}", "exp-selruntime") for i in range(1000)]
    test_count = values.count("test")
    assert 400 <= test_count <= 600, test_count


def test_different_experiment_can_flip_assignment():
    values = {
        assignment_for("tester-1", "exp-selruntime"),
        assignment_for("tester-1", "exp-policy"),
    }
    assert values <= {"control", "test"}


def test_anonymous_hash_is_short_and_not_raw():
    value = anonymous_hash("tester-1")
    assert value.startswith("sha256:")
    assert len(value) == len("sha256:") + 16
    assert "tester-1" not in value
