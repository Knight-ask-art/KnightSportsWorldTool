import pytest

from jhp_testkit.experiment import CatalogError, ExperimentCatalog


def catalog_payload(**overrides):
    experiment = {
        "id": "exp-selruntime",
        "title": "selRunTime",
        "status": "draft",
        "risk": "low",
        "control": {"body.selRunTime": "actual_duration"},
        "test": {"body.selRunTime": "policy_min"},
        "max_submits": 2,
        "cooldown_s": 600,
        "daily_cap": 3,
        "requires_official_control": False,
        "min_sdk": "0.3.0.dev1",
    }
    experiment.update(overrides)
    return {
        "schema": "jhp.testkit.experiments/1",
        "updated_at": "2026-12-07T00:00:00Z",
        "submission_enabled": False,
        "experiments": [experiment],
    }


def test_catalog_loads_and_finds_experiment():
    catalog = ExperimentCatalog.from_dict(catalog_payload())
    experiment = catalog.get("exp-selruntime")
    assert experiment.status == "draft"
    assert experiment.test == {"body.selRunTime": "policy_min"}
    assert catalog.submission_enabled is False


def test_duplicate_ids_are_rejected():
    payload = catalog_payload()
    payload["experiments"].append(dict(payload["experiments"][0]))
    with pytest.raises(CatalogError, match="duplicate"):
        ExperimentCatalog.from_dict(payload)


def test_invalid_status_is_rejected():
    with pytest.raises(CatalogError, match="status"):
        ExperimentCatalog.from_dict(catalog_payload(status="live"))


def test_empty_test_patch_is_rejected():
    with pytest.raises(CatalogError, match="test"):
        ExperimentCatalog.from_dict(catalog_payload(test={}))


def test_invalid_min_sdk_is_rejected():
    with pytest.raises(CatalogError, match="min_sdk"):
        ExperimentCatalog.from_dict(catalog_payload(min_sdk="banana"))



def test_multi_variable_patch_is_rejected():
    payload = catalog_payload()
    payload["experiments"][0]["control"] = {"body.a": 1, "body.b": 1}
    payload["experiments"][0]["test"] = {"body.a": 2, "body.b": 2}
    with pytest.raises(CatalogError, match="exactly one"):
        ExperimentCatalog.from_dict(payload)


def test_invalid_patch_path_is_rejected():
    payload = catalog_payload()
    payload["experiments"][0]["control"] = {}
    payload["experiments"][0]["test"] = {"body..x": 1}
    with pytest.raises(CatalogError, match="invalid patch"):
        ExperimentCatalog.from_dict(payload)


def test_object_patch_value_is_rejected():
    payload = catalog_payload()
    payload["experiments"][0]["control"] = {"body": {"selRunTime": "actual"}}
    payload["experiments"][0]["test"] = {"body.selRunTime": "policy"}
    with pytest.raises(CatalogError, match="must not be an object"):
        ExperimentCatalog.from_dict(payload)


def test_cross_arm_overlap_is_rejected():
    payload = catalog_payload()
    payload["experiments"][0]["control"] = {"body.a": 1}
    payload["experiments"][0]["test"] = {"body.a.b": 2}
    with pytest.raises(CatalogError, match="overlap"):
        ExperimentCatalog.from_dict(payload)


def test_definition_hash_is_stable_and_sensitive():
    first = ExperimentCatalog.from_dict(catalog_payload()).get("exp-selruntime")
    second = ExperimentCatalog.from_dict(catalog_payload()).get("exp-selruntime")
    changed = catalog_payload()
    changed["experiments"][0]["test"] = {"body.selRunTime": "other"}
    third = ExperimentCatalog.from_dict(changed).get("exp-selruntime")
    assert first.definition_hash() == second.definition_hash()
    assert first.definition_hash() != third.definition_hash()


def test_definition_hash_ignores_lifecycle_metadata():
    draft = ExperimentCatalog.from_dict(catalog_payload()).get("exp-selruntime")
    active = ExperimentCatalog.from_dict(
        catalog_payload(status="active", title="renamed", risk="high")
    ).get("exp-selruntime")
    assert draft.definition_hash() == active.definition_hash()




def test_overlapping_patch_paths_are_rejected():
    payload = catalog_payload()
    payload["experiments"][0]["control"] = {"body.a.b": 2, "body.a": 1}
    payload["experiments"][0]["test"] = {"body.a.b": 3, "body.a": 1}
    with pytest.raises(CatalogError, match="overlapping"):
        ExperimentCatalog.from_dict(payload)


def test_missing_parent_multi_leaf_is_rejected():
    payload = catalog_payload()
    payload["experiments"][0]["control"] = {}
    payload["experiments"][0]["test"] = {"body.a": 1, "body.b": 2}
    with pytest.raises(CatalogError, match="exactly one leaf"):
        ExperimentCatalog.from_dict(payload)


def test_bool_and_int_are_distinct_leaves():
    payload = catalog_payload()
    payload["experiments"][0]["control"] = {"body.a": 1, "body.b": 1}
    payload["experiments"][0]["test"] = {"body.a": True, "body.b": 2}
    with pytest.raises(CatalogError, match="exactly one leaf"):
        ExperimentCatalog.from_dict(payload)




def test_missing_and_null_are_distinct():
    payload = catalog_payload()
    payload["experiments"][0]["control"] = {}
    payload["experiments"][0]["test"] = {"body.selRunTime": None}
    catalog = ExperimentCatalog.from_dict(payload)
    assert catalog.get("exp-selruntime").test == {"body.selRunTime": None}



def test_shipped_catalog_is_valid():
    from importlib.resources import files
    from pathlib import Path

    path = Path(str(files("jhp_testkit.data").joinpath("experiments.json")))
    catalog = ExperimentCatalog.load(path)
    assert catalog.submission_enabled is False
    assert catalog.get("exp-selruntime").status == "draft"



def test_missing_catalog_is_readable_error(tmp_path):
    with pytest.raises(CatalogError, match="cannot read"):
        ExperimentCatalog.load(tmp_path / "missing.json")


def test_bad_json_is_readable_error(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(CatalogError, match="cannot parse"):
        ExperimentCatalog.load(path)


def test_visible_excludes_paused_and_retired():
    payload = catalog_payload()
    payload["experiments"].append({
        **payload["experiments"][0],
        "id": "exp-paused",
        "status": "paused",
    })
    payload["experiments"].append({
        **payload["experiments"][0],
        "id": "exp-retired",
        "status": "retired",
    })
    catalog = ExperimentCatalog.from_dict(payload)
    assert [item.id for item in catalog.visible()] == ["exp-selruntime"]
